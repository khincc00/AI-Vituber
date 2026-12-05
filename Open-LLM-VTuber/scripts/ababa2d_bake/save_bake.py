import json,sys,asyncio,urllib.request,websockets,base64,os
OUT=sys.argv[1]
async def ev(ws,expr,i=[0]):
    i[0]+=1
    await ws.send(json.dumps({"id":i[0],"method":"Runtime.evaluate","params":{"expression":expr,"returnByValue":True}}))
    while True:
        r=json.loads(await ws.recv())
        if r.get('id')==i[0]: return r['result']['result'].get('value')
async def main():
    t=[x for x in json.load(urllib.request.urlopen('http://127.0.0.1:9333/json')) if x['type']=='page'][0]
    async with websockets.connect(t['webSocketDebuggerUrl'],max_size=None) as ws:
        meta=json.loads(await ev(ws,"JSON.stringify({W:__bake.W,H:__bake.H,PPU:__bake.PPU,view:__bake.view,joints:__bake.joints,layers:Object.keys(__bake.layers),faces:Object.keys(__bake.faces),mouths:Object.keys(__bake.mouths)})"))
        man={"W":meta["W"],"H":meta["H"],"PPU":meta["PPU"],"view":meta["view"],"joints":meta["joints"],"layers":{},"faces":{},"mouths":{}}
        os.makedirs(OUT,exist_ok=True)
        for kind in ("layers","faces","mouths"):
            os.makedirs(os.path.join(OUT,kind),exist_ok=True)
            for k in meta[kind]:
                d=await ev(ws,f"JSON.stringify(__bake.{kind}[{json.dumps(k)}])")
                d=json.loads(d) if d else None
                if not d: continue
                fn=f"{kind}/{k}.png"
                open(os.path.join(OUT,fn),'wb').write(base64.b64decode(d['png'].split(',')[1]))
                man[kind][k]={"file":fn,"x":d['x'],"y":d['y'],"w":d['w'],"h":d['h']}
        json.dump(man,open(os.path.join(OUT,'puppet.json'),'w'),indent=1)
        print(json.dumps({k:list(man[k].keys()) for k in ("layers","faces","mouths")}), man["joints"])
asyncio.run(main())
