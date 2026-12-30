/* Kiwibit live-view pilot. Original HA adaptation of the tested local viewer.
 * Uses HA's authenticated WebSocket; no account secrets in the card.
 */
class KiwibitLiveCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode:"open"});
    this.generation=0;
    this._onVisibility=()=>{if(document.hidden)this.stop("Viewer hidden");};
    this._onHash=()=>{if(this.active)this.stop("Viewer closed");};
    this._onPageHide=()=>this.stop("Viewer closed");
  }
  setConfig(config) {
    if(!config.entity)throw new Error("Specify the Kiwibit online binary sensor");
    if(this.cfg && this.cfg.entity!==config.entity)this.stop();
    this.cfg=config;
    if(!this.shadowRoot.querySelector("ha-card")){
      this.shadowRoot.innerHTML=`
        <style>
        :host{display:block}ha-card{overflow:hidden;border-color:color-mix(in srgb,#78974F 40%,transparent)}
        .head{display:flex;align-items:center;gap:10px;padding:12px 14px;background:color-mix(in srgb,#78974F 12%,var(--card-background-color));}
        ha-icon{color:#78974F}.heading{flex:1;font-weight:600}.status{font-size:12px;color:var(--secondary-text-color)}
        .screen{position:relative;background:#111;aspect-ratio:16/9;display:none}
        .screen.visible{display:block}video{width:100%;height:100%;object-fit:contain}
        .actions{padding:10px 14px;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
        button{cursor:pointer;border:0;border-radius:18px;background:color-mix(in srgb,#78974F 27%,var(--card-background-color));color:var(--primary-text-color);font:inherit;padding:9px 15px}
        button:disabled{opacity:.45;cursor:default}
        select{font:inherit;color:var(--primary-text-color);background:var(--card-background-color);border:1px solid var(--divider-color);border-radius:12px;padding:6px}
        .detail{font-size:12px;color:var(--secondary-text-color);padding:0 14px 12px;overflow-wrap:anywhere}
        </style>
        <ha-card>
          <div class="head"><ha-icon icon="mdi:bird"></ha-icon><div class="heading"></div><div class="status" aria-live="polite">Ready</div></div>
          <div class="screen"><video autoplay muted playsinline controls></video></div>
          <div class="actions"><button class="play">▶ Live view</button><button class="stop" disabled>Stop</button>
            <select aria-label="Video codec"><option value="auto">Auto codec</option><option value="H265">H.265</option><option value="H264">H.264</option></select></div>
          <div class="detail">On demand · Three-minute battery-saving limit</div>
        </ha-card>`;
      this.q(".play").onclick=()=>this.start();
      this.q(".stop").onclick=()=>this.stop("Stopped");
    }
    this.q(".heading").textContent=config.name||"Bird Feeder · Live";
  }
  q(s){return this.shadowRoot.querySelector(s);}
  set hass(hass){this._hass=hass;}
  connectedCallback(){
    document.addEventListener("visibilitychange",this._onVisibility);
    window.addEventListener("hashchange",this._onHash);
    window.addEventListener("pagehide",this._onPageHide);
    if("IntersectionObserver" in window){
      this.observer=new IntersectionObserver(entries=>{
        if(this.active&&entries.some(e=>!e.isIntersecting))this.stop("Viewer closed");
      },{threshold:0});
      this.observer.observe(this);
    }
  }
  disconnectedCallback(){
    this.stop();this.observer?.disconnect();
    document.removeEventListener("visibilitychange",this._onVisibility);
    window.removeEventListener("hashchange",this._onHash);
    window.removeEventListener("pagehide",this._onPageHide);
  }
  getCardSize(){return this.active?5:2;}
  status(s){if(this.q(".status"))this.q(".status").textContent=s;}
  detail(s){if(this.q(".detail"))this.q(".detail").textContent=s;}
  stop(reason="Ready"){
    ++this.generation;this.active=false;clearTimeout(this.timer);clearInterval(this.stats);
    const unsubscribe=this.unsub;this.unsub=null;
    if(unsubscribe)Promise.resolve().then(()=>unsubscribe()).catch(()=>{});
    const pc=this.pc;this.pc=null;if(pc)pc.close();
    this.dc=null;
    const v=this.q("video");if(v){v.pause();v.srcObject=null;}
    this.q(".screen")?.classList.remove("visible");
    if(this.q(".play")){this.q(".play").disabled=false;this.q(".stop").disabled=true;this.q("select").disabled=false;}
    this.status(reason);
  }
  async start(){
    if(!this._hass||this.active)return;
    if(!window.RTCPeerConnection){this.status("WebRTC unavailable");this.detail("Try your secure Home Assistant URL in Chrome or Safari.");return;}
    this.stop();
    const gen=this.generation;
    this.active=true;this.session=null;this.serial=null;this.ice=[];this.pendingLocal=[];this.pendingRemote=[];
    this.sentOffer=false;this.offering=false;this.seq=0;this.chain=Promise.resolve();
    this.q(".play").disabled=true;this.q(".stop").disabled=false;this.q("select").disabled=true;
    this.q(".screen").classList.add("visible");this.status("Connecting…");this.detail("Waking camera");
    this.timer=setTimeout(()=>this.stop("Battery-saving limit"),180000);
    try{
      const unsub=await this._hass.connection.subscribeMessage(msg=>{
        if(gen!==this.generation)return;
        this.chain=this.chain.then(()=>gen===this.generation?this.event(msg,gen):null)
          .catch(e=>{if(gen===this.generation){this.detail("WebRTC negotiation error: "+(e?.name||"unknown"));this.stop("Connection failed");}});
      },{type:"kiwibit/live/subscribe",entity_id:this.cfg.entity},false);
      if(gen!==this.generation){await unsub();return;}this.unsub=unsub;
    }catch(e){if(gen===this.generation){this.detail(e?.code==="busy"?"Another viewer is active.":"Unable to start; admin access and Kiwibit v0.2.0 required.");this.stop("Unavailable");}}
  }
  async event(m,gen){
    if(m.type==="status"){this.status(m.text);return;}
    if(m.type==="error"){this.detail(m.text);this.stop("Connection failed");return;}
    if(m.type==="ended"){this.stop("Session ended");return;}
    if(m.type==="config"){
      this.serial=m.serial;this.session=m.session;
      if(m.ice?.length)this.ice=m.ice;
      return;
    }
    if(m.type==="peer"){
      if(!this.session||this.offering)return;this.offering=true;
      await this.setup(gen);
      if(gen!==this.generation||!this.pc)return;
      const pc=this.pc;
      const offer=await pc.createOffer();
      await pc.setLocalDescription(offer);
      if(gen!==this.generation)return;
      await this.send("offer",{type:"offer",sdp:pc.localDescription.sdp},gen);
      this.sentOffer=true;
      for(const c of this.pendingLocal)await this.send("ice",c,gen);
      this.pendingLocal=[];this.status("Negotiating video…");return;
    }
    if(m.type==="ice"){
      if(this.pc?.remoteDescription)await this.pc.addIceCandidate(m.payload);
      else this.pendingRemote.push(m.payload);
      return;
    }
    if(m.type==="answer"||m.type==="offer"){
      if(!this.pc)await this.setup(gen);
      const pc=this.pc;if(!pc||gen!==this.generation)return;
      if(m.type==="answer"&&pc.signalingState!=="have-local-offer")return;
      if(m.type==="offer"&&pc.signalingState!=="stable")return;
      try{await pc.setRemoteDescription({type:m.type,sdp:m.payload.sdp});}
      catch(e){
        const parts=m.payload.sdp.split(/^m=/m),head=parts.shift(),blocked=new Set();
        for(const part of parts){if(part.split(" ")[1]==="0"){const mid=part.match(/^a=mid:(\S+)/m);if(mid)blocked.add(mid[1]);}}
        if(!blocked.size)throw e;
        const fixed=head.replace(/^a=group:BUNDLE ([^\r\n]+)/m,(_,ids)=>"a=group:BUNDLE "+ids.split(/\s+/).filter(x=>!blocked.has(x)).join(" "))+"m="+parts.join("m=");
        await pc.setRemoteDescription({type:m.type,sdp:fixed});
      }
      if(gen!==this.generation)return;
      if(m.type==="offer"){
        const a=await pc.createAnswer();await pc.setLocalDescription(a);
        await this.send("answer",{type:"answer",sdp:pc.localDescription.sdp},gen);this.sentOffer=true;
        for(const c of this.pendingLocal)await this.send("ice",c,gen);
        this.pendingLocal=[];
      }
      for(const c of this.pendingRemote){try{await pc.addIceCandidate(c);}catch{}}
      this.pendingRemote=[];
    }
  }
  async send(kind,payload,gen){
    if(gen!==this.generation||!this.session)return;
    await this._hass.callWS({type:"kiwibit/live/signal",session:this.session,kind,payload});
  }
  async setup(gen){
    if(this.pc)return;
    const pc=this.pc=new RTCPeerConnection({iceServers:this.ice});
    pc.addTransceiver("audio",{direction:"sendrecv"});
    const vt=pc.addTransceiver("video",{direction:"recvonly"});
    const codecs=RTCRtpReceiver.getCapabilities("video")?.codecs||[];
    const choice=this.q("select").value;
    if(choice!=="auto"&&!codecs.some(c=>c.mimeType.toUpperCase()==="VIDEO/"+choice)){
      this.detail("This browser does not support "+choice+" over WebRTC.");this.stop("Codec unavailable");return;
    }
    const supported=codecs.filter(c=>choice==="auto"?/video\/(h265|h264)/i.test(c.mimeType):c.mimeType.toUpperCase()==="VIDEO/"+choice);
    if(supported.length)try{vt.setCodecPreferences(supported);}catch{}
    const dc=this.dc=pc.createDataChannel(this.serial);
    dc.binaryType="arraybuffer";
    dc.onopen=()=>{
      if(gen!==this.generation)return;
      this.status("Starting video…");
      setTimeout(()=>{if(gen===this.generation)this.scp("dataChannelConnected",{channelID:1});},400);
      setTimeout(()=>{if(gen===this.generation)this.scp("startLive",{targetId:this.serial,size:"1280x720",resolution:"auto"});},800);
    };
    pc.ontrack=e=>{
      if(gen!==this.generation)return;
      const v=this.q("video");if(!v.srcObject)v.srcObject=new MediaStream();
      v.srcObject.addTrack(e.track);v.play().catch(()=>{});
    };
    pc.onconnectionstatechange=()=>{
      if(gen!==this.generation)return;
      if(pc.connectionState==="failed"){this.detail("WebRTC connection failed. Try on your home network.");this.stop("Connection failed");}
      else if(pc.connectionState==="connected")this.status("Connected");
    };
    pc.onicecandidate=e=>{
      if(!e.candidate||gen!==this.generation)return;
      const c=e.candidate.toJSON();
      if(this.sentOffer)this.send("ice",c,gen).catch(()=>{});
      else this.pendingLocal.push(c);
    };
    this.stats=setInterval(async()=>{
      if(gen!==this.generation||!this.pc)return;
      try{const reports=await pc.getStats();
        for(const r of reports.values())if(r.type==="inbound-rtp"&&r.kind==="video"&&r.framesDecoded>0){
          const v=this.q("video"), codec=reports.get(r.codecId)?.mimeType?.split("/")[1]||"Video";
          this.status("Live");this.detail(codec+(v.videoWidth? " · "+v.videoWidth+" × "+v.videoHeight:"")+" · "+r.framesDecoded+" frames decoded");
        }
      }catch{}
    },5000);
  }
  scp(action,extra){
    if(this.dc?.readyState!=="open")return;
    const requestID=Date.now()+"-"+Math.floor(Math.random()*100000);
    const payload=new TextEncoder().encode(JSON.stringify({action,connectionID:"web",requestID,timeStamp:Math.floor(Date.now()/1000),...extra}));
    const frame=new Uint8Array(12+payload.length),d=new DataView(frame.buffer);
    d.setUint32(0,0xabcd1800);d.setUint16(4,this.seq++);d.setUint16(10,payload.length);frame.set(payload,12);this.dc.send(frame);
  }
}
if(!customElements.get("kiwibit-live-card"))customElements.define("kiwibit-live-card",KiwibitLiveCard);
window.customCards=window.customCards||[];
window.customCards.push({type:"kiwibit-live-card",name:"Kiwibit Live",description:"On-demand Kiwibit live video"});
