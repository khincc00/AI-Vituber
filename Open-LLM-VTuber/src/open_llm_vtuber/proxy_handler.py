import asyncio
import json
import uuid
from typing import Dict, Optional
from fastapi import WebSocket
from loguru import logger
import aiohttp
from starlette.websockets import WebSocketDisconnect

from .proxy_message_queue import ProxyMessageQueue
from .live.screen_share import SCREEN

# Message types sent by text-only clients (studio chat, TikTok reader); any other
# message type means the client is an avatar page that plays the voice.
_TEXT_ONLY_TYPES = {"text-input", "ai-speak-signal", "interrupt-signal", "heartbeat", "pong"}


class ProxyHandler:
    """
    A proxy handler that allows multiple clients to connect through a single WebSocket connection to the server.
    This enables scenarios like having a web client and a live platform both connected to the same VTuber server.
    """

    def __init__(self, server_url: str = "ws://localhost:12393/client-ws"):
        """
        Initialize the proxy handler.

        Args:
            server_url: The WebSocket URL of the actual server
        """
        self.server_url = server_url
        self.server_ws: Optional[aiohttp.ClientWebSocketResponse] = None
        self.clients: Dict[str, WebSocket] = {}
        self.connected = False
        self.server_task: Optional[asyncio.Task] = None
        self.lock = asyncio.Lock()

        # Initialize message queue manager
        self.message_queue = ProxyMessageQueue()
        # True while the AI is talking on its own (proactive speak); a real message cuts it off
        self._proactive_active = False
        # Clients that play the voice (the avatar page). The studio chat and the TikTok
        # reader only send text; if no player is connected, nobody would ever report
        # "playback complete", so the proxy reports it itself.
        self.players: set = set()
        self._heartbeat_task: Optional[asyncio.Task] = None
        self._running = True
        self._session: Optional[aiohttp.ClientSession] = None

    async def connect_to_server(self):
        """Establish a WebSocket connection to the actual server"""
        if self.connected:
            return

        async with self.lock:
            if self.connected:  # Double-check to prevent race conditions
                return

            try:
                # Create session if not exists
                if not self._session:
                    self._session = aiohttp.ClientSession()
                self.server_ws = await self._session.ws_connect(self.server_url)
                self.connected = True
                logger.info(f"Proxy connected to server at {self.server_url}")

                # Initialize message queue with our forward function
                self.message_queue.initialize(self.forward_with_broadcast)

                # Start heartbeat task
                self._heartbeat_task = asyncio.create_task(self._maintain_connection())

                # Start task to receive messages from server
                self.server_task = asyncio.create_task(self.forward_server_messages())
            except Exception as e:
                logger.error(f"Failed to connect to server: {e}")
                if self._session:
                    await self._session.close()
                    self._session = None
                raise

    async def _maintain_connection(self):
        """Maintain connection with heartbeat and automatic reconnection"""
        while self._running:
            try:
                if self.connected and self.server_ws and not self.server_ws.closed:
                    # Send heartbeat
                    await self.server_ws.send_json({"type": "heartbeat"})
                    await asyncio.sleep(30)  # Heartbeat interval
                else:
                    # Try to reconnect
                    logger.info("Connection lost, attempting to reconnect...")
                    try:
                        await self.connect_to_server()
                    except Exception as e:
                        logger.error(f"Reconnection failed: {e}")
                        await asyncio.sleep(5)  # Wait before retry
            except Exception as e:
                logger.error(f"Error in connection maintenance: {e}")
                self.connected = False
                await asyncio.sleep(5)

    async def handle_client_connection(self, websocket: WebSocket):
        """
        Handle a new client connection to the proxy.

        Args:
            websocket: The client's WebSocket connection
        """
        await websocket.accept()

        # Generate a unique client ID
        client_id = str(uuid.uuid4())
        self.clients[client_id] = websocket
        logger.info(
            f"Client {client_id} connected to proxy. Total clients: {len(self.clients)}"
        )

        # Ensure server connection is established
        if not self.connected:
            await self.connect_to_server()

        if self.connected:
            try:
                init_request = {"type": "request-init-config", "client_id": client_id}
                await self.forward_to_server(init_request, client_id)
            except Exception as e:
                logger.error(f"Failed to request initialization: {e}")

        try:
            # Handle messages from this client
            while True:
                message = await websocket.receive_json()
                if message.get("type") not in _TEXT_ONLY_TYPES and client_id not in self.players:
                    self.players.add(client_id)
                    logger.info(f"Client {client_id} is an avatar page (plays the voice)")

                # Process text-input messages through the queue
                if message.get("type") == "text-input":
                    # Queue the message with the sender's ID
                    self.message_queue.queue_message(message, client_id)
                    # A live comment should not wait for the AI's filler talk to finish
                    if self._proactive_active and self.message_queue.conversation_active:
                        await self._cut_proactive_speak()
                # Proactive speak: skip it while the AI is talking or while
                # queued messages (e.g. live comments) are waiting their turn.
                elif message.get("type") == "ai-speak-signal":
                    if (
                        self.message_queue.conversation_active
                        or self.message_queue.has_pending_messages()
                    ):
                        logger.debug("Skipping proactive speak: AI busy or messages waiting")
                    else:
                        self.message_queue.conversation_active = True
                        self._proactive_active = True
                        await self.forward_to_server(message, client_id)
                # Handle interrupt signals
                elif message.get("type") == "interrupt-signal":
                    logger.info(
                        "Received interrupt signal, marking conversation as inactive"
                    )
                    # Mark conversation as inactive to allow processing of next message
                    self.message_queue.conversation_active = False
                    # Forward the interrupt signal directly
                    await self.forward_to_server(message, client_id)
                else:
                    # Forward other message types directly
                    await self.forward_to_server(message, client_id)

        except WebSocketDisconnect:
            await self.handle_client_disconnect(client_id)
        except Exception as e:
            logger.error(f"Error handling client connection: {e}")
            await self.handle_client_disconnect(client_id)

    async def _cut_proactive_speak(self) -> None:
        """Stop the AI's own talk on the server and on every page, so the queue moves on."""
        logger.info("New message while the AI talks on its own: interrupting it")
        self._proactive_active = False
        try:
            await self.forward_to_server({"type": "interrupt-signal", "text": ""})
        except Exception as e:
            logger.error(f"Could not interrupt proactive speak on the server: {e}")
        await self.broadcast_to_clients({"type": "interrupt-signal", "text": "conversation-interrupted"})
        self.message_queue.conversation_active = False

    async def handle_client_disconnect(self, client_id: str):
        """
        Handle a client disconnection.

        Args:
            client_id: The ID of the disconnected client
        """
        self.clients.pop(client_id, None)
        self.players.discard(client_id)
        logger.info(
            f"Client {client_id} removed. Remaining clients: {len(self.clients)}"
        )

        # If no clients are connected, disconnect from the server
        if not self.clients and self.connected:
            await self.disconnect()

    async def disconnect(self):
        """Disconnect from the server"""
        self._running = False

        # Cancel heartbeat task
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
            try:
                await self._heartbeat_task
            except asyncio.CancelledError:
                pass

        if self.server_ws and not self.server_ws.closed:
            await self.server_ws.close()

        if self.server_task:
            self.server_task.cancel()

        # Close session
        if self._session:
            await self._session.close()
            self._session = None

        self.connected = False
        # Stop and clear the message queue
        self.message_queue.stop()
        self.message_queue.clear()
        logger.info("Proxy disconnected from server")

    async def forward_to_server(self, message: dict, sender_id: Optional[str] = None):
        """
        Forward a message from a client to the server.

        Args:
            message: The message to forward
            sender_id: ID of the client sending the message, to exclude from broadcast
        """
        if not self.connected or not self.server_ws:
            await self.connect_to_server()

        if self.server_ws and not self.server_ws.closed:
            # Screen mode (Khin Studio): let the AI see the shared screen
            await self.server_ws.send_json(SCREEN.attach(message))

    async def forward_server_messages(self):
        """Forward messages from server to all connected clients"""
        try:
            while self.connected and self.server_ws and not self.server_ws.closed:
                try:
                    msg = await self.server_ws.receive()

                    if msg.type == aiohttp.WSMsgType.TEXT:
                        try:
                            # Parse the message
                            if not msg.data:  # Check if data is empty
                                continue

                            data = json.loads(msg.data)
                            if not data:  # Check if parsed data is empty
                                continue

                            # Track conversation state for every conversation,
                            # including ones started by proactive speak, so queued
                            # messages wait until the AI has finished talking.
                            if (
                                data.get("type") == "control"
                                and data.get("text") == "conversation-chain-start"
                            ):
                                self.message_queue.conversation_active = True
                            elif (
                                data.get("type") == "control"
                                and data.get("text") == "conversation-chain-end"
                            ):
                                logger.info("Received conversation end signal")
                                self._proactive_active = False
                                self.message_queue.conversation_active = False

                            # Broadcast the message to all clients
                            await self.broadcast_to_clients(data)

                            # No avatar page open: nobody plays the voice, so end the
                            # turn here instead of letting the conversation hang.
                            if data.get("type") == "backend-synth-complete" and not self.players:
                                logger.warning("No avatar page connected (open / or /live): reply not played")
                                await self.forward_to_server({"type": "frontend-playback-complete"})
                        except json.JSONDecodeError as e:
                            logger.error(f"Failed to parse message data: {e}")
                            continue
                    elif msg.type == aiohttp.WSMsgType.ERROR:
                        logger.error(f"WebSocket error: {self.server_ws.exception()}")
                        break
                    elif msg.type == aiohttp.WSMsgType.CLOSED:
                        break
                except Exception as e:
                    logger.error(f"Error processing server message: {e}")
                    await asyncio.sleep(1)
        except Exception as e:
            logger.error(f"Error forwarding server messages: {e}")
        finally:
            self.connected = False
            self.message_queue.conversation_active = False
            logger.info("Server message forwarding ended")

    async def broadcast_to_clients(
        self, message: dict, exclude_client: Optional[str] = None
    ):
        """
        Broadcast a message to all connected clients.

        Args:
            message: The message to broadcast
            exclude_client: Optional client ID to exclude from broadcast
        """
        if not message:  # Add null check
            return

        disconnected_clients = []

        # Log message, but handle audio data specially to avoid huge logs
        log_msg = (
            message.copy()
            if "audio" not in message
            else {
                **{k: v for k, v in message.items() if k != "audio"},
                "audio": f"[Audio data, {len(message.get('audio') or '')} bytes truncated]",
            }
        )

        if "volumes" in log_msg and len(log_msg.get("volumes", [])) > 10:
            log_msg["volumes"] = f"[{len(message.get('volumes', []))} volume values]"

        logger.debug(f"Broadcasting to clients (excluding {exclude_client}): {log_msg}")

        for client_id, websocket in self.clients.items():
            # Skip the excluded client
            if exclude_client and client_id == exclude_client:
                continue

            try:
                await websocket.send_json(message)
            except Exception as e:
                logger.error(f"Error sending to client {client_id}: {e}")
                disconnected_clients.append(client_id)

        # Clean up disconnected clients
        for client_id in disconnected_clients:
            await self.handle_client_disconnect(client_id)

    async def forward_with_broadcast(
        self, message: dict, sender_id: Optional[str] = None
    ):
        """
        Forward message to server and handle any necessary broadcasting

        Args:
            message: The message to forward
            sender_id: ID of the client sending the message
        """
        # A queued message (a comment) is starting: from now on the AI is answering it,
        # and only its own filler talk may ever be interrupted, never this reply.
        if message.get("type") == "text-input":
            self._proactive_active = False

        # Forward to server
        await self.forward_to_server(message, sender_id)

        # For transcription messages, broadcast to other clients
        if message.get("type") == "user-input-transcription":
            await self.broadcast_to_clients(message, exclude_client=sender_id)
