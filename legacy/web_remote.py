"""web_remote.py — the self-contained operator page served at GET /.

One file, no build step, no external assets (CSP-safe): inline CSS + JS. Touch-first
so it drives from a phone or tablet. Live state via EventSource(/events); on link
loss it flips to DISCONNECTED and greys every state colour so a stale LIVE can never
read as green.
"""

REMOTE_HTML = r'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
<title>SlideQueue Remote</title>
<style>
  :root{
    /* The look shared with the SlideQueue window and CallTime: almost black, dark grey cards with a
       hairline border, see-through buttons with a thin coloured outline. Green = on screen, blue =
       the next action or what is selected, red = remove, errors, disconnected. */
    --bg:#09090a; --card:#161618; --card2:#1f1f23; --row:#121214; --line:#303036; --hair:#2a2a2f;
    --text:#f4f4f6; --dim:#a0a0aa; --muted:#8b8b96;
    --accent:#e5484d; --accent-dim:#c93c41;
    --live:#2ecc71; --loading:#f59e0b; --blue:#3b82f6; --bad:#e5484d;
    --blue-fill:#0f1a30; --blue-text:#a9c8ff; --live-fill:#0e2419; --live-text:#8ff0b8;
  }
  *{box-sizing:border-box; -webkit-tap-highlight-color:transparent;}
  html,body{margin:0; height:100%;}
  body{background:var(--bg); color:var(--text);
       font-family:"Segoe UI",system-ui,-apple-system,sans-serif; font-size:15px;
       display:flex; flex-direction:column; overflow:hidden;}

  header{display:flex; align-items:center; gap:12px; padding:12px 16px;
         background:var(--card); border-bottom:1px solid var(--line);}
  header h1{font-size:16px; font-weight:700; margin:0; letter-spacing:.2px;}
  header .sub{font-size:11px; color:var(--muted); font-weight:400;}
  .conn{margin-left:auto; display:flex; align-items:center; gap:7px; font-size:12px; color:var(--dim);}
  .dot{width:11px; height:11px; border-radius:50%; background:var(--muted);}
  .dot.ok{background:var(--live);}  .dot.off{background:var(--accent);}

  /* transport bar — drives the LIVE deck */
  .transport{display:flex; align-items:center; gap:8px; padding:10px 16px;
             background:var(--card); border-bottom:1px solid var(--line); flex-wrap:wrap;}
  .transport .live-name{flex:1 1 140px; min-width:120px; font-size:13px; color:var(--dim);
             white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}
  .slidepos{font-variant-numeric:tabular-nums; font-size:13px; color:var(--dim);
            min-width:64px; text-align:center;}
  button{font-family:inherit; font-size:14px; color:var(--text); background:var(--card2);
          border:1px solid var(--line); border-radius:12px; padding:11px 14px; cursor:pointer;
          min-height:44px; touch-action:manipulation;}
  button:active{transform:translateY(1px);}
  button:disabled{opacity:.4; cursor:not-allowed;}
  button.primary{background:var(--blue-fill); border-color:var(--blue); color:var(--blue-text);}
  button.go{background:var(--live-fill); border-color:var(--live); color:var(--live-text);}
  .gotobox{display:flex; gap:6px; align-items:center;}
  .gotobox input{width:58px; font-size:14px; padding:10px; border-radius:8px;
       background:var(--bg); border:1px solid var(--line); color:var(--text); text-align:center;}

  main{flex:1 1 auto; display:grid; grid-template-columns:1fr; gap:12px;
       padding:12px 16px; overflow:auto;}
  @media(min-width:820px){ main{grid-template-columns:3fr 2fr;} }
  section{background:var(--card); border:1px solid var(--hair); border-radius:14px;
          display:flex; flex-direction:column; min-height:120px; overflow:hidden;}
  section h2{font-size:11px; font-weight:700; letter-spacing:.8px; color:var(--dim);
             margin:0; padding:12px 14px 8px; text-transform:uppercase;}
  .list{padding:6px 8px 10px; overflow:auto; flex:1 1 auto;}
  .empty{color:var(--muted); font-size:13px; padding:22px 14px; text-align:center;}

  /* queue rows */
  .row{display:flex; align-items:center; gap:8px; padding:9px 8px; margin:4px 2px;
       background:var(--row); border:1px solid var(--hair); border-radius:10px;
       position:relative;}
  .row.live{border-color:var(--live); background:var(--live-fill); box-shadow:0 0 0 1px var(--live);}
  .row.loading{border-color:var(--loading); background:#2a2010; box-shadow:0 0 0 1px var(--loading);}
  .row.dragging{opacity:.5;}
  .handle{cursor:grab; color:var(--muted); font-size:18px; padding:0 4px; touch-action:none;
          user-select:none;}
  .idx{color:var(--muted); font-size:12px; min-width:20px; text-align:right;
       font-variant-numeric:tabular-nums;}
  .badge{font-size:11px; font-weight:700; color:#fff; border-radius:4px; padding:2px 6px;}
  .b-pptx{background:#c9580a;} .b-key{background:#1d6fd6;} .b-pdf{background:var(--accent);} .b-url{background:var(--blue);}
  .b-html{background:var(--blue);} .b-link{background:var(--blue);}
  .b-unknown{background:var(--muted);} .b-other{background:var(--muted);}
  /* up to two lines, not one cut line: a Hebrew title starts at its right end, which a one-line cut hides */
  .name{flex:1 1 auto; font-size:14px; overflow-wrap:anywhere; display:-webkit-box; -webkit-box-orient:vertical;
        -webkit-line-clamp:2; overflow:hidden;}
  .tags{display:flex; gap:4px; flex-wrap:wrap;}
  .tag{font-size:11px; padding:2px 8px; border-radius:10px; white-space:nowrap;}
  .t-updated{background:#3a2a12; color:var(--loading); cursor:pointer;}
  .t-view{background:var(--card2); color:var(--dim);}
  .t-missing{background:#3a1c1c; color:var(--bad);}
  .state{font-size:11px; font-weight:700; letter-spacing:.5px; padding:3px 8px; border-radius:6px;
         min-width:64px; text-align:center;}
  .s-LOADING{background:#3a2f12; color:var(--loading);}
  .s-LIVE{background:#123a2c; color:var(--live);}
  .row .arm{padding:8px 12px; min-height:38px; font-size:13px; background:transparent;
            border-color:var(--live); color:var(--live-text);}
  .row .rm{padding:8px 10px; min-height:38px; color:var(--bad); background:transparent; border-color:transparent;}
  .dropline{height:3px; background:var(--blue); border-radius:2px; margin:2px 6px;}

  /* folder rows */
  .frow{display:flex; align-items:center; gap:8px; padding:9px 8px; margin:4px 2px;
        background:var(--row); border:1px solid var(--hair); border-radius:10px;}
  .frow.notready{opacity:.5;}
  .frow .meta{font-size:11px; color:var(--muted); white-space:nowrap;}
  .frow .add{padding:8px 12px; min-height:38px; font-size:13px;}

  /* machines strip — every SlideQueue this one can drive. flex:none — the body is a full-height
     column and this strip scrolls sideways, so the browser may otherwise shrink it below its cards
     when the queue is long: the cards squashed and their second line ran over the border. */
  .machines{flex:none; display:flex; gap:8px; padding:10px 16px; overflow-x:auto;
            background:var(--bg); border-bottom:1px solid var(--line);}
  .machines[hidden]{display:none;}
  .mcard{flex:0 0 auto; min-width:150px; max-width:220px; display:grid;
         grid-template-columns:auto 1fr auto; grid-template-rows:auto auto; column-gap:8px;
         align-items:center; padding:8px 10px; background:var(--card); border:1px solid var(--line);
         border-radius:12px; cursor:pointer; text-align:left;}
  .mcard.driving{border-color:var(--blue); background:var(--blue-fill); box-shadow:0 0 0 1px var(--blue);}
  .mcard .tick{grid-row:1 / 3; display:flex; align-items:center; padding:6px 2px;}
  .mcard .tick input{width:20px; height:20px; accent-color:var(--blue); margin:0;}
  .mcard .mname{font-size:13px; font-weight:700; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}
  .mcard .mslide{font-size:12px; color:var(--dim); font-variant-numeric:tabular-nums; text-align:right;}
  .mcard .mstat{grid-column:2 / 4; font-size:11px; color:var(--muted); white-space:nowrap;
                overflow:hidden; text-overflow:ellipsis;}
  .mcard .mstat.live{color:var(--live);} .mcard .mstat.loading{color:var(--loading);}
  .mcard .mstat.bad{color:var(--bad);}
  .drive-name{font-size:12px; font-weight:700; color:var(--text); white-space:nowrap;}
  .drive-name[hidden], .together[hidden]{display:none;}
  .together{display:flex; align-items:center; gap:7px; font-size:12px; color:var(--dim);
            padding:6px 10px; border:1px solid var(--line); border-radius:12px; min-height:44px;
            cursor:pointer; user-select:none;}
  .together input{width:18px; height:18px; accent-color:var(--blue); margin:0;}
  .together.on{border-color:var(--blue); color:var(--blue-text); background:var(--blue-fill);}
  .together.alone.on{border-color:#f59e0b; color:#f59e0b; background:rgba(245,158,11,.12);}
  .together.alone input{accent-color:#f59e0b;}
  .alonebar{margin:8px 12px 0; padding:8px 12px; border:1px solid #f59e0b; border-radius:8px; color:#f59e0b;
            background:rgba(245,158,11,.10); font-size:13px; font-weight:600;}
  .alonebar[hidden]{display:none;}

  /* disconnected → grey everything so stale state can't read as live. "stale" = the machine
     being driven is out of reach (the strip stays usable to switch); "hostdown" = this page's
     own SlideQueue is out of reach (everything greys). */
  body.stale .transport, body.stale main, body.hostdown .machines{filter:grayscale(1) brightness(.8);}
  body.stale .transport, body.stale main, body.hostdown .machines{pointer-events:none;}
  .banner{display:none; background:var(--accent); color:#fff; text-align:center;
          padding:8px; font-size:13px; font-weight:600;}
  body.stale .banner, body.hostdown .banner{display:block;}

  #toast{position:fixed; left:50%; bottom:18px; transform:translateX(-50%);
         background:var(--bad); color:#fff; padding:10px 16px; border-radius:8px;
         font-size:13px; opacity:0; transition:opacity .2s; pointer-events:none; max-width:90%;}
  #toast.show{opacity:1;}
  .logline{font-size:11px; color:var(--muted); padding:2px 16px 10px; min-height:16px;
           white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}

  .uploadbar{display:flex; align-items:center; gap:10px; padding:2px 12px 8px;}
  .urlbar{display:flex; align-items:center; gap:8px; padding:2px 12px 8px;}
  .urlbar input{flex:1 1 auto; min-width:80px; font-size:14px; padding:10px; border-radius:8px;
       background:var(--bg); border:1px solid var(--line); color:var(--text);}
  button.up{background:var(--card2); border:1px solid var(--line); font-size:13px; padding:9px 14px; white-space:nowrap;}
  .upstat{font-size:11px; color:var(--dim); white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}
  .list.dragover{outline:2px dashed var(--blue); outline-offset:-4px; background:rgba(59,130,246,.07);}
  /* Display: the output and presenter screens, Presenter View, NDI output (SlideQueue 1.7) */
  .displaybox{margin:10px 16px 0; background:var(--card); border:1px solid var(--hair); border-radius:14px;
              padding:8px 14px;}
  .displaybox[hidden]{display:none;}
  .displaybox summary{cursor:pointer; font-size:11px; font-weight:700; letter-spacing:.8px; color:var(--dim);
                      text-transform:uppercase; padding:4px 0; list-style-position:inside;}
  .displaybox .dsum{font-size:12px; font-weight:400; letter-spacing:0; text-transform:none; color:var(--muted);
                    margin-left:8px;}
  .dgrid{display:flex; flex-wrap:wrap; gap:10px 16px; align-items:center; padding:8px 0;}
  .dgrid + .dgrid{border-top:1px solid var(--hair);}
  .dgrid label{display:flex; gap:8px; align-items:center; font-size:13px; color:var(--dim);}
  .dgrid select{font-size:13px; padding:8px 10px; border-radius:8px; background:var(--bg);
                border:1px solid var(--line); color:var(--text); min-width:200px;}
  .dgrid input[type=checkbox]{width:18px; height:18px; accent-color:var(--blue); margin:0;}
  .dgrid button{min-height:38px; padding:8px 12px; font-size:13px;}
  .dnote{font-size:11px; color:var(--muted); padding:0 0 6px;}
  .nstat.on{color:var(--live);} .nstat.bad{color:var(--bad);}
</style>
</head>
<body>
  <div id="banner" class="banner">DISCONNECTED — reconnecting…</div>
  <header>
    <div>
      <h1>SlideQueue <span class="sub">Remote</span></h1>
    </div>
    <div class="conn"><span id="dot" class="dot"></span><span id="connlabel">connecting…</span></div>
  </header>

  <div id="machines" class="machines" hidden></div>
  <div id="alonebar" class="alonebar" hidden>This machine works alone: other machines can't control it, and it doesn't control them.</div>

  <div class="transport">
    <span id="drivename" class="drive-name" hidden></span>
    <div id="livename" class="live-name">No deck live</div>
    <button id="prev" title="Previous slide">‹ Slide</button>
    <span id="slidepos" class="slidepos">–/–</span>
    <button id="next" title="Next slide">Slide ›</button>
    <div class="gotobox">
      <input id="gotoN" type="number" min="1" inputmode="numeric" placeholder="#">
      <button id="goto" class="go">Go</button>
    </div>
    <button id="nextdeck" class="primary" title="Next presentation — advance the queue">Next ▶▶</button>
    <button id="disarm" title="Clear output">Disarm</button>
    <button id="saveview" title="Save this deck's Presenter View or notes window (dividers and notes text) for its next Arm" disabled>Save view</button>
    <label id="togetherbox" class="together" hidden title="The slide, Go, Next and Disarm buttons also go to every ticked machine">
      <input id="together" type="checkbox"> <span id="togetherlabel">Send to ticked</span>
    </label>
    <label id="alonebox" class="together alone" title="Other machines can't control this one, and it doesn't control them">
      <input id="alone" type="checkbox"> <span>Work alone</span>
    </label>
  </div>

  <details id="displaybox" class="displaybox" hidden>
    <summary>Display<span id="displaysum" class="dsum"></span></summary>
    <div class="dgrid">
      <label>Output screen <select id="d-output"></select></label>
      <label>Presenter screen <select id="d-presenter"></select></label>
      <label><input id="d-pview" type="checkbox"> Presenter View</label>
      <button id="d-refresh" class="up">&#8635; Refresh screens</button>
    </div>
    <div class="dgrid" id="d-ndi">
      <label><input id="n-on" type="checkbox"> NDI output</label>
      <label><input id="n-pv" type="checkbox"> Presenter screen too</label>
      <span id="n-stat" class="dsum nstat"></span>
    </div>
    <div class="dnote">Screen changes apply to the next deck opened; Reload the live deck to apply them now.</div>
  </details>

  <div id="logline" class="logline"></div>

  <main>
    <section>
      <h2>Queue</h2>
      <div class="urlbar">
        <input id="urlinput" type="url" inputmode="url" placeholder="Paste a Google Slides / web URL…">
        <button id="urladd" class="up">Add URL</button>
      </div>
      <div id="queue" class="list"></div>
    </section>
    <section>
      <h2>Folder</h2>
      <div class="uploadbar">
        <input id="fileinput" type="file" multiple hidden>
        <button id="uploadbtn" class="up">⬆ Upload file</button>
        <span id="uploadstat" class="upstat"></span>
      </div>
      <div id="folder" class="list"></div>
    </section>
  </main>

  <div id="toast"></div>

<script>
(function(){
  "use strict";
  // token from ?token= or #token=
  var params = new URLSearchParams(location.search || (location.hash||"").replace(/^#/,"?"));
  var TOKEN = params.get("token") || "";
  var state = null;         // last full snapshot of the machine being driven
  var connected = false;    // the driven machine's live stream is up

  // ---- machines: this page's SlideQueue ("local") and the others it can drive ----
  var mid = params.get("m") || "local";   // the machine being driven
  var localState = null, localConnected = false;
  var driveState = null, driveConnected = false, driveES = null, driveTimer = null;
  var fleet = {self:{id:"", name:"This PC"}, machines:[]};
  function load(key, dflt){ try{ var v=localStorage.getItem(key); return v===null?dflt:JSON.parse(v); }catch(e){ return dflt; } }
  function save(key, v){ try{ localStorage.setItem(key, JSON.stringify(v)); }catch(e){} }
  var ticked = load("sq.ticked", []);      // machines the transport also drives when "together" is on
  var together = !!load("sq.together", false);
  function base(){ return mid==="local" ? "" : "/m/"+encodeURIComponent(mid); }
  function withToken(url){ return TOKEN ? url+(url.indexOf("?")<0?"?":"&")+"token="+encodeURIComponent(TOKEN) : url; }
  function machineInfo(m){
    for(var i=0;i<fleet.machines.length;i++) if(fleet.machines[i].mid===m) return fleet.machines[i];
    return null;
  }
  function machineName(m){
    if(m==="local") return (fleet.self&&fleet.self.name) || "This PC";
    var i=machineInfo(m); return i ? i.name : m;
  }
  // Work alone (1.16.0): the machine this page comes from takes no command from another SlideQueue and sends none.
  function alone(){ return !!(localState && localState.alone); }
  function targets(){
    var t=[mid];
    if(together && !alone()) ticked.forEach(function(x){ if(t.indexOf(x)<0 && (x==="local"||machineInfo(x))) t.push(x); });
    return t;
  }

  function hdrs(){ var h={"Content-Type":"application/json"}; if(TOKEN) h["X-SlideQueue-Token"]=TOKEN; return h; }
  function toast(msg){ var t=document.getElementById("toast"); t.textContent=msg; t.classList.add("show");
                       clearTimeout(toast._t); toast._t=setTimeout(function(){t.classList.remove("show");},2600); }

  function post(path, body){
    return fetch(base()+path, {method:"POST", headers:hdrs(), body:JSON.stringify(body||{})})
      .then(function(r){ return r.json().catch(function(){return {ok:false,error:"bad response"};}); })
      .then(function(res){ if(!res.ok){ toast(res.error||"rejected"); } return res; })
      .catch(function(){ toast("network error"); return {ok:false}; });
  }

  // ---- rendering -------------------------------------------------------
  function fmtSize(n){ if(n>=1048576) return (n/1048576).toFixed(1)+" MB";
                       if(n>=1024) return Math.round(n/1024)+" KB"; return n+" B"; }
  function fmtDate(sec){
    try{
      var d=new Date(sec*1000);
      return d.toLocaleDateString([], {month:"short", day:"numeric"})+" "
           + d.toLocaleTimeString([], {hour:"2-digit", minute:"2-digit"});   // e.g. "Jul 5 14:30"
    }catch(e){ return ""; }
  }

  function render(){
    var al = alone();
    document.getElementById("alone").checked = al;
    document.getElementById("alonebox").classList.toggle("on", al);
    document.getElementById("alonebar").hidden = !al;
    renderMachines();
    if(!state){ renderEmpty(); return; }
    var live = state.active_index>=0 ? (state.queue[state.active_index]||null) : null;
    document.getElementById("livename").textContent = live ? ("LIVE: "+live.name) : "No deck live";
    var sp = state.slide||{current:0,count:0};
    document.getElementById("slidepos").textContent = (sp.count? (sp.current+"/"+sp.count):"–/–");
    var haveLive = !!live && live.state==="LIVE" && connected;
    var group = together && targets().length > 1;      // other ticked machines get the buttons too
    ["prev","next","goto","gotoN"].forEach(function(id){ document.getElementById(id).disabled = !(haveLive || group); });
    document.getElementById("disarm").disabled = !((live && connected) || group);
    // Save view (1.11.0): the machine on screen only, while its PowerPoint deck is on air with Presenter View
    document.getElementById("saveview").disabled = !(connected && state.can_save_view);
    // "Next presentation" advances the queue; enabled whenever there's a next deck to go to
    document.getElementById("nextdeck").disabled =
      !((connected && !state.busy && state.active_index < (state.queue||[]).length - 1) || group);
    renderQueue(state.queue||[], state.active_index);
    renderFolder(state.folder||[]);
    renderDisplay(state.display);
  }

  // ---- display: output / presenter screens, Presenter View, NDI ----------
  function fillSelect(id, options, value){
    var sel=document.getElementById(id);
    var want=JSON.stringify(options)+"|"+value;
    if(sel._was===want) return;
    sel._was=want; sel.innerHTML="";
    options.forEach(function(o){ var op=document.createElement("option"); op.value=o[0]; op.textContent=o[1];
                                 sel.appendChild(op); });
    sel.value=value==null?"":value;
  }
  function renderDisplay(d){
    var box=document.getElementById("displaybox");
    if(!d || !d.monitors || !d.monitors.length){ box.hidden=true; return; }
    box.hidden=false;
    var screens=d.monitors.map(function(m){ return [m.label, m.label]; });
    fillSelect("d-output", screens, d.output);
    fillSelect("d-presenter", screens, d.presenter);
    document.getElementById("d-pview").checked=!!d.presenter_view;
    var sum="Output: "+(d.output||"\u2013")+" \u00b7 Presenter View "+(d.presenter_view?"on":"off");
    var n=d.ndi||{};
    var nbox=document.getElementById("d-ndi");
    if(!n.available){
      nbox.querySelectorAll("input,select").forEach(function(x){ x.disabled=true; });
      document.getElementById("n-stat").textContent="NDI isn't available on this computer";
      document.getElementById("n-stat").className="dsum nstat";
    } else {
      nbox.querySelectorAll("input,select").forEach(function(x){ x.disabled=false; });
      document.getElementById("n-pv").checked=!!n.presenter;
      document.getElementById("n-on").checked=!!n.enabled;
      var st=n.status||{};
      var live=(st.audience==="live"||st.presenter==="live"||st.audience==="running"||st.presenter==="running");
      var sends=n.sends||{};
      document.getElementById("n-stat").textContent=n.enabled ? ("sends the output screen: "+(st.audience||"off")+(sends.presenter?(" \u00b7 presenter screen: "+(st.presenter||"off")):"")) : "off (it sends the output screen)";
      document.getElementById("n-stat").className="dsum nstat"+(n.enabled?(live?" on":""):"");
      if(n.enabled) sum+=" \u00b7 NDI on";
    }
    document.getElementById("displaysum").textContent=sum;
  }
  function ndiSend(){
    post("/ndi/set", {enabled:document.getElementById("n-on").checked,
                      presenter:document.getElementById("n-pv").checked});
  }

  function renderEmpty(){
    document.getElementById("livename").textContent = "No deck live";
    document.getElementById("slidepos").textContent = "\u2013/\u2013";
    ["prev","next","goto","gotoN","disarm","saveview","nextdeck"].forEach(function(id){ document.getElementById(id).disabled = true; });
    var q=document.getElementById("queue"); q.innerHTML="";
    var e=document.createElement("div"); e.className="empty"; e.textContent="Waiting for "+machineName(mid)+"\u2026";
    q.appendChild(e);
    document.getElementById("folder").innerHTML = "";
  }

  // ---- machines strip ----------------------------------------------------
  function cardInfo(m){
    // -> {name, stat, cls, slide} for one card
    if(m==="local"){
      var s=localState, live=s&&s.active_index>=0 ? (s.queue||[])[s.active_index] : null;
      var sp=(s&&s.slide)||{current:0,count:0};
      if(!localConnected) return {name:machineName("local"), stat:"not reachable", cls:"bad", slide:""};
      return {name:machineName("local"), stat: live ? (live.state+" \u00b7 "+live.name) : "idle",
              cls: live ? (live.state==="LIVE"?"live":(live.state==="LOADING"?"loading":"")) : "",
              slide: sp.count ? (sp.current+"/"+sp.count) : ""};
    }
    var i=machineInfo(m);
    if(!i) return {name:m, stat:"gone", cls:"bad", slide:""};
    if(i.status!=="online") return {name:i.name, stat:i.status, cls:"bad", slide:""};
    var cls = i.live_state==="LIVE"?"live":(i.live_state==="LOADING"?"loading":"");
    return {name:i.name, stat: (i.live_name ? (i.live_state+" \u00b7 "+i.live_name) : "idle")
                               + (i.alone ? " \u00b7 works alone" : ""), cls:cls,
            slide: i.slide&&i.slide.count ? (i.slide.current+"/"+i.slide.count) : ""};
  }
  function renderMachines(){
    var strip=document.getElementById("machines");
    var ids=["local"].concat(fleet.machines.map(function(x){ return x.mid; }));
    if(mid!=="local" && ids.indexOf(mid)<0) ids.push(mid);
    var many = ids.length > 1;
    strip.hidden = !many;
    document.getElementById("drivename").hidden = !many;
    document.getElementById("togetherbox").hidden = !many;
    document.getElementById("drivename").textContent = machineName(mid)+":";
    var others = targets().length - 1;
    document.getElementById("togetherbox").classList.toggle("on", together && !alone());
    document.getElementById("together").checked = together;
    document.getElementById("together").disabled = alone();
    document.getElementById("togetherlabel").textContent =
      alone() ? "Not sent: works alone" : (together ? ("Also to "+others+" ticked") : "Send to ticked");
    strip.innerHTML="";
    if(!many) return;
    ids.forEach(function(m){
      var c=cardInfo(m);
      var card=document.createElement("div");
      card.className="mcard"+(m===mid?" driving":"");
      card.title="Drive "+c.name;
      card.setAttribute("role","button"); card.tabIndex=0;
      var tick=document.createElement("label"); tick.className="tick"; tick.title="Tick: the transport buttons go here too";
      var cb=document.createElement("input"); cb.type="checkbox"; cb.checked=ticked.indexOf(m)>=0;
      cb.setAttribute("aria-label", "Send to "+c.name+" too");
      cb.addEventListener("change", function(){
        ticked = ticked.filter(function(x){ return x!==m; });
        if(cb.checked) ticked.push(m);
        save("sq.ticked", ticked); render();
      });
      tick.appendChild(cb); tick.addEventListener("click", function(e){ e.stopPropagation(); });
      card.appendChild(tick);
      var nm=document.createElement("div"); nm.className="mname"; nm.textContent=c.name; card.appendChild(nm);
      var sl=document.createElement("div"); sl.className="mslide"; sl.textContent=c.slide; card.appendChild(sl);
      var st=document.createElement("div"); st.className="mstat "+c.cls; st.textContent=c.stat; card.appendChild(st);
      card.addEventListener("click", function(){ drive(m); });
      card.addEventListener("keydown", function(e){ if(e.key==="Enter"||e.key===" "){ e.preventDefault(); drive(m); } });
      strip.appendChild(card);
    });
  }

  function renderQueue(items, activeIdx){
    var box=document.getElementById("queue");
    box.innerHTML="";
    if(!items.length){ box.innerHTML='<div class="empty">Queue is empty — add from the Folder panel</div>'; return; }
    items.forEach(function(it, i){
      var row=document.createElement("div");
      row.className="row"+(it.state==="LIVE"?" live":"")+(it.state==="LOADING"?" loading":"");
      row.dataset.index=i;

      var handle=document.createElement("span"); handle.className="handle"; handle.textContent="⠿";
      handle.addEventListener("pointerdown", function(e){ startDrag(e, i, row); });
      row.appendChild(handle);

      var idx=document.createElement("span"); idx.className="idx"; idx.textContent=(i+1); row.appendChild(idx);

      var badge=document.createElement("span"); badge.className="badge b-"+it.type; badge.textContent=typeLabel(it.type); row.appendChild(badge);

      var name=document.createElement("span"); name.className="name"; name.textContent=it.name; row.appendChild(name);

      var tags=document.createElement("span"); tags.className="tags";
      // 1.14.0: chips are for exceptions only, as in the window: no "folder" chip, no state chip on an idle deck
      if(it.open_error){ var bad=document.createElement("span"); bad.className="tag t-missing"; bad.textContent="failed";
                         bad.title=it.open_error; tags.appendChild(bad); }
      if(it.updated_on_disk){ var u=document.createElement("span"); u.className="tag t-updated"; u.textContent="updated ⟳";
        u.addEventListener("click", function(){ post("/deck/reload", {index:i}); }); tags.appendChild(u); }
      if(it.file_missing){ var m=document.createElement("span"); m.className="tag t-missing"; m.textContent="missing"; tags.appendChild(m); }
      if(it.view_saved){ var v=document.createElement("span"); v.className="tag t-view"; v.textContent="view saved";
                         v.title="This presentation's Presenter View is saved and comes back on every Arm"; tags.appendChild(v); }
      row.appendChild(tags);

      if(it.state!=="IDLE"){ var st=document.createElement("span"); st.className="state s-"+it.state; st.textContent=it.state; row.appendChild(st); }

      var arm=document.createElement("button"); arm.className="arm"; arm.textContent=(it.state==="LIVE"?"Reload":"Arm");
      arm.disabled = !connected || state.busy;
      arm.addEventListener("click", function(){ post("/deck/arm", {index:i}); });
      row.appendChild(arm);

      var rm=document.createElement("button"); rm.className="rm"; rm.textContent="✕";
      rm.disabled = !connected;
      rm.addEventListener("click", function(){ post("/queue/remove", {index:i}); });
      row.appendChild(rm);

      box.appendChild(row);
    });
  }

  function renderFolder(files){
    var box=document.getElementById("folder");
    box.innerHTML="";
    if(!files.length){ box.innerHTML='<div class="empty">No watch folder / no files</div>'; return; }
    files.forEach(function(f){
      var row=document.createElement("div"); row.className="frow"+(f.ready?"":" notready");
      var badge=document.createElement("span"); badge.className="badge b-"+f.type; badge.textContent=typeLabel(f.type); row.appendChild(badge);
      var name=document.createElement("span"); name.className="name"; name.textContent=f.filename; row.appendChild(name);
      var meta=document.createElement("span"); meta.className="meta"; meta.textContent=fmtSize(f.size)+" · "+fmtDate(f.date); row.appendChild(meta);
      var add=document.createElement("button"); add.className="add";
      if(f.type==="other"){ add.textContent="not a deck"; add.disabled=true; }   // kept in the folder, never shown
      else if(f.already_queued){ add.textContent="queued"; add.disabled=true; }
      else if(!f.ready){ add.textContent="copying…"; add.disabled=true; }
      else { add.textContent="Add"; add.disabled=!connected;
             add.addEventListener("click", function(){ post("/queue/add", {filename:f.filename}); }); }
      row.appendChild(add);
      box.appendChild(row);
    });
  }

  // ---- pointer drag reorder (touch-friendly) --------------------------
  var drag=null;
  function startDrag(e, index, row){
    if(!connected) return;
    e.preventDefault();
    drag={from:index, row:row, line:null, target:index};
    row.classList.add("dragging");
    row.setPointerCapture && row.setPointerCapture(e.pointerId);
    window.addEventListener("pointermove", onDragMove);
    window.addEventListener("pointerup", endDrag, {once:true});
  }
  function onDragMove(e){
    if(!drag) return;
    var box=document.getElementById("queue");
    var rows=[].slice.call(box.querySelectorAll(".row"));
    var target=rows.length;
    for(var i=0;i<rows.length;i++){
      var r=rows[i].getBoundingClientRect();
      if(e.clientY < r.top + r.height/2){ target=i; break; }
    }
    drag.target=target;
    if(drag.line) drag.line.remove();
    drag.line=document.createElement("div"); drag.line.className="dropline";
    if(target>=rows.length) box.appendChild(drag.line);
    else box.insertBefore(drag.line, rows[target]);
  }
  function endDrag(e){
    window.removeEventListener("pointermove", onDragMove);
    if(!drag) return;
    if(drag.line) drag.line.remove();
    drag.row.classList.remove("dragging");
    var from=drag.from, target=drag.target;
    var dest = target<=from ? target : target-1;
    drag=null;
    if(dest!==from && dest>=0){ post("/queue/reorder", {from:from, to:dest}); }
  }

  // ---- transport buttons ----------------------------------------------
  // With "together" on, a transport button goes to the driven machine AND every ticked one, at once.
  function cmd(path, body){
    var t=targets();
    if(t.length<=1) return post(path, body);
    return fetch("/fleet/send", {method:"POST", headers:hdrs(),
                                 body:JSON.stringify({targets:t, path:path, body:body||{}})})
      .then(function(r){ return r.json().catch(function(){ return {ok:false, results:{}}; }); })
      .then(function(res){
        var bad=[];
        Object.keys(res.results||{}).forEach(function(m){
          var r=res.results[m]; if(!r.ok) bad.push(machineName(m)+": "+(r.error||"rejected"));
        });
        if(bad.length) toast(bad.join(" \u00b7 ")); else if(!res.ok && res.error) toast(res.error);
        return res;
      })
      .catch(function(){ toast("network error"); return {ok:false}; });
  }
  document.getElementById("d-output").addEventListener("change", function(e){ post("/display/set", {output:e.target.value}); });
  document.getElementById("d-presenter").addEventListener("change", function(e){ post("/display/set", {presenter:e.target.value}); });
  document.getElementById("d-pview").addEventListener("change", function(e){ post("/display/set", {presenter_view:e.target.checked}); });
  document.getElementById("d-refresh").addEventListener("click", function(){ post("/display/refresh", {}); });
  ["n-on","n-pv"].forEach(function(id){ document.getElementById(id).addEventListener("change", ndiSend); });
  document.getElementById("prev").addEventListener("click", function(){ cmd("/slide/prev",{}); });
  document.getElementById("next").addEventListener("click", function(){ cmd("/slide/next",{}); });
  document.getElementById("nextdeck").addEventListener("click", function(){ cmd("/queue/next",{}); });
  document.getElementById("goto").addEventListener("click", function(){
    var n=parseInt(document.getElementById("gotoN").value,10); if(n>0) cmd("/slide/goto",{n:n}); });
  document.getElementById("disarm").addEventListener("click", function(){ cmd("/deck/disarm",{}); });
  // never to the ticked machines: a view is saved for the deck on the screen you are looking at
  document.getElementById("saveview").addEventListener("click", function(){ post("/deck/save-view",{}); });
  // always to the machine this page comes from, never to the one being driven through it
  document.getElementById("alone").addEventListener("change", function(e){
    fetch("/machine/alone", {method:"POST", headers:hdrs(), body:JSON.stringify({on: !!e.target.checked})})
      .then(function(r){ return r.json().catch(function(){ return {ok:false, error:"bad response"}; }); })
      .then(function(res){ if(!res.ok){ toast(res.error||"rejected"); render(); } })
      .catch(function(){ toast("network error"); render(); });
  });
  document.getElementById("together").addEventListener("change", function(e){
    together=e.target.checked; save("sq.together", together); render(); });

  // ---- SSE live connection --------------------------------------------
  // Two streams: this page's own SlideQueue (always; it also carries the machines list) and,
  // while another machine is driven, that machine's stream relayed through this one.
  function sync(){
    state = mid==="local" ? localState : driveState;
    connected = mid==="local" ? localConnected : driveConnected;
    var hostdown = !localConnected, stale = !connected;
    document.body.classList.toggle("hostdown", hostdown);
    document.body.classList.toggle("stale", stale);
    var banner=document.getElementById("banner");
    if(hostdown) banner.textContent="DISCONNECTED \u2014 reconnecting\u2026";
    else if(stale){
      var i=machineInfo(mid);
      banner.textContent = machineName(mid)+(i&&i.status==="needs token"
        ? " needs a token \u2014 set it in SlideQueue Settings \u203a Machines"
        : " is not reachable \u2014 reconnecting\u2026");
    }
    document.getElementById("dot").className="dot "+(connected?"ok":"off");
    document.getElementById("connlabel").textContent = connected?"connected":"disconnected";
    render();
  }
  function onData(from, ev){
    var data; try{ data=JSON.parse(ev.data); }catch(e){ return; }
    if(from==="local"){
      if(data.type==="machines"){ fleet=data; sync(); }
      else if(data.type==="state"){ localState=data; if(data.machine) fleet.self=data.machine; localConnected=true; sync(); }
      else if(data.type==="slide"){ if(localState){ localState.slide=data.slide; render(); } }
      else if(data.type==="log" && mid==="local"){ document.getElementById("logline").textContent=data.source+": "+data.message; }
    } else if(from===mid){
      if(data.type==="state"){ driveState=data; driveConnected=true; sync(); }
      else if(data.type==="slide"){ if(driveState){ driveState.slide=data.slide; render(); } }
      else if(data.type==="log"){ document.getElementById("logline").textContent=data.source+": "+data.message; }
    }
  }
  function connect(){
    var es=new EventSource(withToken("/events"));
    es.onopen=function(){ localConnected=true; sync(); };
    es.onerror=function(){
      localConnected=false; sync();
      if(es.readyState===EventSource.CLOSED) setTimeout(connect, 2000);   // a refused stream is never retried by the browser
    };
    es.onmessage=function(ev){ onData("local", ev); };
  }
  function connectDrive(){
    clearTimeout(driveTimer);
    if(driveES){ driveES.close(); driveES=null; }
    if(mid==="local") return;
    var me=mid;
    var es=new EventSource(withToken(base()+"/events"));
    driveES=es;
    es.onopen=function(){ if(me===mid){ driveConnected=true; sync(); } };
    es.onerror=function(){
      if(me!==mid) return;
      driveConnected=false; sync();
      if(es.readyState===EventSource.CLOSED){ driveTimer=setTimeout(function(){ if(me===mid) connectDrive(); }, 2000); }
    };
    es.onmessage=function(ev){ onData(me, ev); };
  }
  function drive(m){
    if(m===mid) return;
    mid=m; driveState=null; driveConnected=false;
    try{ var u=new URL(location.href); if(m==="local") u.searchParams.delete("m"); else u.searchParams.set("m", m);
         history.replaceState(null, "", u.toString()); }catch(e){}
    document.getElementById("logline").textContent="";
    connectDrive(); sync();
  }

  // ---- upload files from this device into the host's watch folder ----------
  var upStatTimer=null;
  function setUpStat(msg){
    document.getElementById("uploadstat").textContent=msg||"";
    clearTimeout(upStatTimer);
    if(msg) upStatTimer=setTimeout(function(){ document.getElementById("uploadstat").textContent=""; },4000);
  }
  function typeLabel(t){ return t==="link" ? "URL" : t==="other" ? "FILE" : String(t||"").toUpperCase().slice(0,4); }
  function uploadFiles(files){
    if(!connected){ toast("not connected"); return; }
    Array.prototype.forEach.call(files, function(f){
      setUpStat("Uploading "+f.name+"…");
      var url=withToken(base()+"/folder/upload?name="+encodeURIComponent(f.name));
      fetch(url,{method:"POST",body:f})
        .then(function(r){ return r.json().catch(function(){return {ok:false,error:"bad response"};}); })
        .then(function(res){ if(res.ok){ setUpStat("Uploaded "+res.filename); } else { toast(res.error||"upload failed"); setUpStat(""); } })
        .catch(function(){ toast("upload network error"); setUpStat(""); });
    });
  }
  // ---- add a URL (Google Slides / web) to the queue ------------------------
  function addUrl(){
    var el=document.getElementById("urlinput"); var u=(el.value||"").trim();
    if(!u) return;
    if(!/^https?:\/\//i.test(u)){ toast("URL must start with http:// or https://"); return; }
    post("/queue/add", {url:u}).then(function(res){ if(res && res.ok){ el.value=""; } });
  }
  document.getElementById("urladd").addEventListener("click", addUrl);
  document.getElementById("urlinput").addEventListener("keydown", function(e){ if(e.key==="Enter") addUrl(); });

  document.getElementById("uploadbtn").addEventListener("click", function(){ document.getElementById("fileinput").click(); });
  document.getElementById("fileinput").addEventListener("change", function(e){ uploadFiles(e.target.files); e.target.value=""; });
  var folderEl=document.getElementById("folder");
  folderEl.addEventListener("dragover", function(e){ e.preventDefault(); folderEl.classList.add("dragover"); });
  folderEl.addEventListener("dragleave", function(){ folderEl.classList.remove("dragover"); });
  folderEl.addEventListener("drop", function(e){ e.preventDefault(); folderEl.classList.remove("dragover");
    if(e.dataTransfer && e.dataTransfer.files) uploadFiles(e.dataTransfer.files); });

  sync();
  connect();
  connectDrive();
})();
</script>
</body>
</html>
'''
