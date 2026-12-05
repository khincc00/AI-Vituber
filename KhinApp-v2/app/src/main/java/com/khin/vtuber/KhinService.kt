package com.khin.vtuber

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager

/**
 * Foreground service: keeps Khin reading the live and talking while the phone is
 * locked or another app (for example TikTok) is in front.
 */
class KhinService : Service() {
    private var wakeLock: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            Engine.disconnect()
            stopSelf()
            return START_NOT_STICKY
        }
        Engine.init(this)
        val username = intent?.getStringExtra(EXTRA_USERNAME) ?: Engine.settings.username
        val notification = buildNotification(username)
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(1, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK)
        } else {
            startForeground(1, notification)
        }
        if (wakeLock == null) {
            wakeLock = (getSystemService(Context.POWER_SERVICE) as PowerManager)
                .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "khin:live").apply { acquire(6 * 60 * 60 * 1000L) }
        }
        if (username.isNotBlank()) Engine.connect(username)
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        wakeLock?.let { if (it.isHeld) it.release() }
        wakeLock = null
        super.onDestroy()
    }

    private fun buildNotification(username: String): Notification {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CHANNEL, "Khin live", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE,
        )
        val stop = PendingIntent.getService(
            this, 1, Intent(this, KhinService::class.java).setAction(ACTION_STOP), PendingIntent.FLAG_IMMUTABLE,
        )
        return Notification.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("Khin lagi nemenin live")
            .setContentText("Membaca live @$username")
            .setContentIntent(open)
            .addAction(Notification.Action.Builder(null, "Putuskan", stop).build())
            .setOngoing(true)
            .build()
    }

    companion object {
        private const val CHANNEL = "khin_live"
        const val EXTRA_USERNAME = "username"
        const val ACTION_STOP = "com.khin.vtuber.STOP"

        fun start(context: Context, username: String) {
            context.startForegroundService(
                Intent(context, KhinService::class.java).putExtra(EXTRA_USERNAME, username)
            )
        }

        fun stop(context: Context) {
            Engine.disconnect()
            context.stopService(Intent(context, KhinService::class.java))
        }
    }
}
