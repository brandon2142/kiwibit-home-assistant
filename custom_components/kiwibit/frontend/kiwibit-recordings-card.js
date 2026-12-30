/* British common names for the Kiwibit scientific species labels. */
const KIWIBIT_BIRD_NAMES = Object.freeze({
  "erithacus rubecula":"Robin", "turdus merula":"Blackbird", "corvus corax":"Raven",
  "cyanistes caeruleus":"Blue Tit", "parus caeruleus":"Blue Tit", "parus major":"Great Tit",
  "periparus ater":"Coal Tit", "parus ater":"Coal Tit", "aegithalos caudatus":"Long-tailed Tit",
  "poecile palustris":"Marsh Tit", "parus palustris":"Marsh Tit",
  "poecile montanus":"Willow Tit", "parus montanus":"Willow Tit",
  "lophophanes cristatus":"Crested Tit", "passer domesticus":"House Sparrow",
  "passer montanus":"Tree Sparrow", "fringilla coelebs":"Chaffinch",
  "fringilla montifringilla":"Brambling", "carduelis carduelis":"Goldfinch",
  "chloris chloris":"Greenfinch", "carduelis chloris":"Greenfinch",
  "spinus spinus":"Siskin", "carduelis spinus":"Siskin",
  "linaria cannabina":"Linnet", "carduelis cannabina":"Linnet",
  "pyrrhula pyrrhula":"Bullfinch", "coccothraustes coccothraustes":"Hawfinch",
  "prunella modularis":"Dunnock", "troglodytes troglodytes":"Wren",
  "sitta europaea":"Nuthatch", "certhia familiaris":"Treecreeper",
  "turdus philomelos":"Song Thrush", "turdus viscivorus":"Mistle Thrush",
  "turdus iliacus":"Redwing", "turdus pilaris":"Fieldfare",
  "sturnus vulgaris":"Starling", "pica pica":"Magpie", "garrulus glandarius":"Jay",
  "corvus corone":"Carrion Crow", "corvus cornix":"Hooded Crow",
  "corvus frugilegus":"Rook", "corvus monedula":"Jackdaw", "coloeus monedula":"Jackdaw",
  "columba palumbus":"Woodpigeon", "columba oenas":"Stock Dove",
  "columba livia":"Rock Dove", "streptopelia decaocto":"Collared Dove",
  "dendrocopos major":"Great Spotted Woodpecker", "dryobates minor":"Lesser Spotted Woodpecker",
  "dendrocopos minor":"Lesser Spotted Woodpecker", "picus viridis":"Green Woodpecker",
  "regulus regulus":"Goldcrest", "sylvia atricapilla":"Blackcap",
  "curruca communis":"Whitethroat", "sylvia communis":"Whitethroat",
  "phylloscopus collybita":"Chiffchaff", "phylloscopus trochilus":"Willow Warbler",
  "motacilla alba":"Pied Wagtail", "motacilla cinerea":"Grey Wagtail",
  "ficedula hypoleuca":"Pied Flycatcher", "muscicapa striata":"Spotted Flycatcher",
  "saxicola rubicola":"Stonechat", "emberiza citrinella":"Yellowhammer",
  "accipiter nisus":"Sparrowhawk", "buteo buteo":"Buzzard", "milvus milvus":"Red Kite",
  "phasianus colchicus":"Pheasant"
});
function kiwibitBirdName(value, fallback) {
  if (typeof value !== "string" || !value.trim()) return fallback;
  const original = value.trim();
  const normalized = original.toLowerCase().replace(/\s+/g, " ");
  return Object.hasOwn(KIWIBIT_BIRD_NAMES, normalized) ? KIWIBIT_BIRD_NAMES[normalized] : original;
}
/* Kiwibit recent recording card, admin-only API; no account secrets stored. */
class KiwibitRecordingsCard extends HTMLElement {
  constructor(){
    super(); this.attachShadow({mode:"open"}); this.rows=[]; this.limit=5; this.gen=0; this.playGen=0;
    this.visible=false; this._visibility=()=>{if(document.hidden)this.stop();else if(this.visible)this.refresh();};
    this._hash=()=>this.stop();
  }
  setConfig(cfg){
    if(!cfg.entity)throw Error("Specify the Kiwibit online sensor");
    if(this.cfg?.entity!==cfg.entity){this.gen++;this.stop();this.rows=[];}
    this.cfg=cfg;
    if(this.q("ha-card"))return;
    this.shadowRoot.innerHTML=`<style>
      :host{display:block} ha-card{overflow:hidden;border-color:color-mix(in srgb,#78974F 35%,transparent)}
      .head{display:flex;align-items:center;gap:10px;padding:12px 14px;background:color-mix(in srgb,#78974F 12%,var(--card-background-color))}
      .title{flex:1;font-weight:600}ha-icon{color:#78974F}button{color:var(--primary-text-color);font:inherit;cursor:pointer;border:0;background:none}
      .refresh{padding:6px;display:flex;align-items:center;justify-content:center}.status{padding:8px 14px;color:var(--secondary-text-color);font-size:12px}
      .item{width:100%;display:flex;align-items:center;padding:9px 14px;gap:12px;text-align:left;border-top:1px solid var(--divider-color)}
      .item:focus-visible,.refresh:focus-visible,.more:focus-visible{outline:2px solid #78974f;outline-offset:-2px}
      .thumb{background:var(--secondary-background-color);border-radius:8px;width:104px;flex:none;aspect-ratio:16/9;display:grid;place-items:center;overflow:hidden}
      .thumb img{height:100%;width:100%;object-fit:cover}.text{min-width:0;flex:1;display:grid;gap:4px}
      .name{font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.meta,.day{font-size:12px;color:var(--secondary-text-color)}
      .day{padding:9px 14px 2px;font-weight:600}.more{display:block;margin:8px auto;padding:7px 12px;color:var(--primary-color)}
      .player{display:none;background:#151515;color:white}.player.open{display:block}.playerhead{display:flex;align-items:center;gap:8px;padding:8px 12px}
      .playerlabel{flex:1}.player button{color:white;padding:4px 8px}.player ha-icon{color:white}video,ha-hls-player{width:100%;display:block;aspect-ratio:16/9;background:black}
      .playerstatus{font-size:12px;padding:8px 12px;overflow-wrap:anywhere} [hidden]{display:none!important}
    </style><ha-card><div class="head"><ha-icon icon="mdi:bird"></ha-icon><div class="title">Recent captures</div>
      <button class="refresh" title="Refresh captures" aria-label="Refresh captures"><ha-icon icon="mdi:refresh"></ha-icon></button></div>
      <div class="player"><div class="playerhead"><span class="playerlabel"></span><button class="mode" hidden>Original video</button><button class="force" hidden>Re-encode</button><button class="close" aria-label="Close playback"><ha-icon icon="mdi:close"></ha-icon></button></div><div class="screen"></div><div class="playerstatus" aria-live="polite"></div></div>
      <div class="status" aria-live="polite">Loading captures…</div><div class="list"></div><button class="more" hidden>Show more captures</button>
    </ha-card>`;
    this.q(".refresh").onclick=()=>this.refresh(true);this.q(".close").onclick=()=>this.stop();
    this.q(".more").onclick=()=>{this.limit+=5;this.renderRows();};
  }
  q(s){return this.shadowRoot.querySelector(s);}
  set hass(v){this._hass=v;if(this.visible&&!this.loaded&&!this.busy)this.refresh();}
  connectedCallback(){
    document.addEventListener("visibilitychange",this._visibility);window.addEventListener("hashchange",this._hash);
    if("IntersectionObserver" in window){
      this.observer=new IntersectionObserver(entries=>{const seen=entries.some(e=>e.isIntersecting);
        if(seen&&!this.visible){this.visible=true;this.refresh();}
        else if(!seen&&this.visible){this.visible=false;if(!this.q(".player")?.classList.contains("open"))this.stop();}
      });this.observer.observe(this);
    }else{this.visible=true;this.refresh();}
    this.timer=setInterval(()=>{if(this.visible&&!document.hidden)this.refresh();},300000);
  }
  disconnectedCallback(){
    this.gen++;this.visible=false;this.loaded=false;this.busy=false;this.stop();this.observer?.disconnect();clearInterval(this.timer);
    document.removeEventListener("visibilitychange",this._visibility);window.removeEventListener("hashchange",this._hash);
    this.rows=[];this.q(".list")?.replaceChildren();
  }
  getCardSize(){return 5;}
  status(s){if(this.q(".status"))this.q(".status").textContent=s;}
  async refresh(force=false){
    if(!this._hass||!this.cfg||!this.visible||document.hidden||this.busy)return;
    if(this._hass.user&&!this._hass.user.is_admin){this.status("Administrator access required");return;}
    this.busy=true;this.loaded=true;const gen=++this.gen;this.q(".refresh").disabled=true;
    try{
      const r=await this._hass.callWS({type:"kiwibit/recordings/list",entity_id:this.cfg.entity,refresh:force});
      if(gen!==this.gen)return;
      this.rows=Array.isArray(r.recordings)?r.recordings:[];
      this.status(this.rows.length?this.rows.length+" capture"+(this.rows.length===1?"":"s")+" · Last 24 hours":"No captures in the last 24 hours");
      this.renderRows();
    }catch(e){if(gen===this.gen)this.status("Couldn't retrieve captures. Tap refresh to retry.");}
    finally{if(gen===this.gen){this.busy=false;this.q(".refresh").disabled=false;}}
  }
  date(ts){
    const d=new Date(ts*1000),today=new Date(),yesterday=new Date();yesterday.setDate(today.getDate()-1);
    const same=(a,b)=>a.toDateString()===b.toDateString();
    return same(d,today)?"Today":same(d,yesterday)?"Yesterday":d.toLocaleDateString(undefined,{weekday:"short",day:"numeric",month:"short"});
  }
  time(ts){return new Date(ts*1000).toLocaleTimeString([],{hour:"2-digit",minute:"2-digit"});}
  mediaURL(value){
    try{if(typeof value!=="string"||!value.startsWith("/api/kiwibit/media/"))return null;
      const u=new URL(value,window.location.origin);return u.origin===window.location.origin&&u.searchParams.has("authSig")?u.href:null;}catch{return null;}
  }
  renderRows(){
    const list=this.q(".list");list.replaceChildren();let previous;
    for(const row of this.rows.slice(0,this.limit)){
      const day=this.date(row.timestamp);
      if(day!==previous){const heading=document.createElement("div");heading.className="day";heading.textContent=day;list.append(heading);previous=day;}
      const b=document.createElement("button");b.className="item";b.type="button";b.onclick=()=>this.play(row);
      const thumb=document.createElement("div");thumb.className="thumb";const fallback=document.createElement("ha-icon");fallback.setAttribute("icon","mdi:image-outline");thumb.append(fallback);
      const url=this.mediaURL(row.thumbnail);if(url){const img=document.createElement("img");img.alt="";img.loading="lazy";img.referrerPolicy="no-referrer";img.onload=()=>fallback.remove();img.onerror=()=>img.remove();img.src=url;thumb.append(img);}
      const text=document.createElement("div");text.className="text";const name=document.createElement("div");name.className="name";name.textContent=kiwibitBirdName(row.bird,"Unidentified capture");if(row.bird&&name.textContent!==row.bird)name.title=row.bird;
      const meta=document.createElement("div");meta.className="meta";meta.textContent=this.time(row.timestamp)+(typeof row.duration==="number"?" · "+Math.round(row.duration)+" sec":"")+(row.ready?" · Ready":"");text.append(name,meta);
      const play=document.createElement("ha-icon");play.setAttribute("icon","mdi:play-circle-outline");b.append(thumb,text,play);list.append(b);
    }
    this.q(".more").hidden=this.rows.length<=this.limit;
  }
  stop(){
    this.playGen++;
    const screen=this.q(".screen");
    if(screen){for(const el of screen.querySelectorAll("video,ha-hls-player")){if(el.tagName==="VIDEO"){el.pause();el.removeAttribute("src");el.load();}else{el.url=undefined;}}screen.replaceChildren();}
    this.q(".player")?.classList.remove("open");
  }
  async play(row,original=false,force=false){
    this.stop();const gen=this.playGen;this.q(".player").classList.add("open");this.q(".playerlabel").textContent=kiwibitBirdName(row.bird,"Capture")+" · "+this.time(row.timestamp);
    this.q(".playerstatus").textContent="Loading recording…";const mode=this.q(".mode"),retry=this.q(".force");mode.hidden=true;retry.hidden=true;
    try{
      const result=await this._hass.callWS({type:"kiwibit/recordings/play",entity_id:this.cfg.entity,handle:row.handle,original,force});
      if(gen!==this.playGen)return;
      const compat=this.mediaURL(result.compatible);
      const useCompat=!original&&!!compat;
      const url=useCompat?compat:this.mediaURL(result.url);if(!url)throw Error("invalid URL");
      mode.hidden=!compat;mode.textContent=useCompat?"Original video":"Compatible video";
      mode.onclick=()=>this.play(row,useCompat);
      retry.hidden=!useCompat||force;retry.onclick=()=>this.play(row,false,true);
      if(useCompat)this.q(".playerstatus").textContent=result.ready?"Loading prepared video…":"Preparing compatible video…";
      const video=document.createElement("video");video.controls=true;video.playsInline=true;video.autoplay=true;video.preload="metadata";
      if(useCompat||result.format==="mp4"||video.canPlayType("application/vnd.apple.mpegurl")){
        video.addEventListener("loadeddata",()=>{if(gen===this.playGen)this.q(".playerstatus").textContent=video.videoWidth?"":"No video track decoded. Try the other playback mode.";});
        video.addEventListener("error",()=>{if(gen===this.playGen)this.q(".playerstatus").textContent="Playback failed (browser/media error "+(video.error?.code||"?")+"). Try the other playback mode.";});
        video.src=url;this.q(".screen").append(video);video.play().catch(()=>{if(gen===this.playGen&&!video.error)this.q(".playerstatus").textContent="Press play to start the recording.";});
      }else{
        if(!customElements.get("ha-hls-player")){
          try{const h=await window.loadCardHelpers?.();h?.createCardElement({type:"picture-entity",entity:this.cfg.entity});}catch{}
          await Promise.race([customElements.whenDefined("ha-hls-player"),new Promise(r=>setTimeout(r,1500))]);
        }
        if(gen!==this.playGen)return;
        if(!customElements.get("ha-hls-player")){
          this.q(".playerstatus").textContent="This browser's HLS player is unavailable. Try Safari or open an existing camera card first.";return;
        }
        const player=document.createElement("ha-hls-player");player.hass=this._hass;player.controls=true;player.autoplay=true;player.playsinline=true;
        this.q(".screen").append(player);player.url=url;this.q(".playerstatus").textContent="If the clip does not load, try Safari or refresh the capture.";
      }
      this.q(".player").scrollIntoView({block:"nearest",behavior:"smooth"});
    }catch(e){if(gen===this.playGen)this.q(".playerstatus").textContent="Recording unavailable. Refresh captures and try again.";}
  }
}
if(!customElements.get("kiwibit-recordings-card"))customElements.define("kiwibit-recordings-card",KiwibitRecordingsCard);
window.customCards=window.customCards||[];window.customCards.push({type:"kiwibit-recordings-card",name:"Kiwibit Recent Captures",description:"Recent bird feeder recordings with tap-to-play"});
