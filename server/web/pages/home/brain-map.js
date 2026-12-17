const svg=(tag,attrs,parent,text)=>{
  const el=document.createElementNS("http://www.w3.org/2000/svg",tag);
  for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);
  if(text!=null)el.textContent=text;
  parent.append(el);
  return el;
};

function layout(nodes,edges,w,h){
  const clamp=(v,a,b)=>Math.max(a,Math.min(v,b));
  const iterations=Math.min(80,Math.max(16,Math.floor(4600/Math.max(1,nodes.length))));
  for(let i=0;i<iterations;i++){
    for(const n of nodes){
      n.dx=(w/2-n.x)*.028;n.dy=(h/2-n.y)*.035;
    }
    function push(a,b,force){
      let dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy)||1;
      const f=force(d)/d;
      a.dx+=dx*f;a.dy+=dy*f;b.dx-=dx*f;b.dy-=dy*f;
    }
    for(const [i,a] of nodes.entries())for(let j=0;j<i;j++){
      const b=nodes[j];
      push(a,b,d=>-Math.min(18,5300/(d*d)));
      if(Math.abs(a.x-b.x)<95&&Math.abs(a.y-b.y)<46){
        const off=(a.y>b.y?1:-1)*(46-Math.abs(a.y-b.y))*.33;
        a.dy+=off;b.dy-=off;
      }
    }
    for(const {a,b} of edges)push(a,b,d=>(d-Math.min(132,w*.3))*.11);
    for(const n of nodes){
      n.x=clamp(n.x+n.dx,56,w-56);n.y=clamp(n.y+n.dy,22,h-35);
    }
  }
}

// Replay is paced by elapsed wall time, so delayed frames never add delay per edge.
function replayPace(count){
  const first=55, cap=10000, frameMargin=330;
  const step=Math.min(365,(cap-first-frameMargin)/Math.max(1,count-1));
  return {first,step,draw:Math.min(135,Math.max(45,step*.65))};
}

export function charts(body,lab,make,selected,remember){
  const wrap=make("section",null,"br-sky");
  const stage=make("div",null,"br-stage");
  const bar=make("div",null,"br-graphbar");
  const meta=make("small",lab.topics+" / "+lab.capacity+" practice topics");
  bar.append(make("strong","Graph view"),meta);
  const controls=make("div",null,"br-dock");
  const btn=(label,name,fn)=>{
    const el=make("button",label);
    el.type="button";el.title=name;el.setAttribute("aria-label",name);el.onclick=fn;
    return el;
  };
  stage.append(bar);
  const legend=make("div",null,"br-legend br-map-key");
  legend.setAttribute("aria-label","Graph legend");
  for(const [kind,label] of [["topic","Topic"],["lesson","Accepted practice"],["tool","Verified tool"],["similar","Similar wording"]]){
    legend.append(make("span",label,kind));
  }
  wrap.append(stage,legend);
  body.append(wrap);
  const w=Math.max(280,stage.clientWidth||720),h=w<520?460:550;
  const graph=svg("svg",{viewBox:"0 0 "+w+" "+h,"aria-label":"Knowledge graph. Scroll to move the page. Use Alt and the wheel or plus or minus to zoom. Use arrow keys to pan.",tabindex:0,class:"br-map"},stage);
  const scene=svg("g",{class:"br-scene"},graph);
  const edgeLayer=svg("g",{},scene),nodeLayer=svg("g",{},scene);
  const reduced=matchMedia("(prefers-reduced-motion: reduce)");
  const names={topic:"Topic",lesson:"Practice",tool:"Verified tool"};
  const nodeById=new Map();
  const links=lab.links.filter(([a,b])=>a!==b);
  const ids=[...new Set(links.flatMap(([a,b])=>[a,b]))];
  const nodes=ids.map((id,i)=>{
    const angle=2*Math.PI*i/ids.length-.55;
    const node={id,name:id.slice(id.indexOf("/")+1),kind:id.split("/")[0],x:w*(.5+.34*Math.cos(angle)),y:h*(.5+.34*Math.sin(angle)),degree:0};
    nodeById.set(id,node);
    return node;
  });
  const edges=links.map(([u,v,n,first])=>{
    const a=nodeById.get(u),b=nodeById.get(v),similar=a.kind==="lesson";
    a.degree++;b.degree++;
    return {a,b,n,similar,first};
  });
  layout(nodes,edges,w,h);
  const dated=edges.some(e=>!e.similar)&&edges.every(e=>e.similar||e.first>0);
  const ordered=[...edges].sort((a,b)=>a.similar-b.similar||(dated&&!a.similar?a.first-b.first:0));
  const order=new Map(ordered.map((e,i)=>[e,i]));
  const pace=replayPace(edges.length);
  let replayStart=0,resumeIndex=0;
  let finishTimer, moveTimer=0, onscreen=true;
  const seen=new Set(), arrivals=new Map(), incident=new Map(nodes.map(node=>[node,[]]));
  let view={x:0,y:0,s:1},hover=null,index=edges.length,current=null,playing=false,timer,drag,suppressClick=false;
  selected=nodeById.has(selected)?selected:null;
  function geometry(changed=nodes){
    const affected=changed===nodes ? edges : new Set(changed.flatMap(n=>incident.get(n)));
    for(const {a,b,el} of affected){
      el.setAttribute("x1",a.x);el.setAttribute("y1",a.y);
      el.setAttribute("x2",b.x);el.setAttribute("y2",b.y);
    }
    for(const n of changed)n.el.setAttribute("transform","translate("+n.x+" "+n.y+")");
  }
  for(const e of edges){
    incident.get(e.a).push(e);incident.get(e.b).push(e);
    e.el=svg("line",{class:e.similar?"br-similar":"","vector-effect":"non-scaling-stroke"},edgeLayer);
  }
  for(const n of nodes){
    const g=n.el=svg("g",{class:"br-node br-kind-"+n.kind,tabindex:0,role:"button","aria-label":names[n.kind]+" · "+n.name,"data-node":n.id},nodeLayer);
    const r=4+Math.min(7,Math.sqrt(n.degree)*2);
    svg("circle",{r:r+6,class:"br-hit"},g);
    svg("circle",{r,class:"br-point"},g);
    svg("text",{y:r+16,"text-anchor":"middle"},g,n.name);
    g.onpointerenter=g.onfocus=()=>{hover=n.id;refresh();};
    g.onpointerleave=g.onblur=()=>{hover=null;refresh();};
    g.onclick=()=>{
      if(suppressClick)return;
      pause();finishArrivals();current=null;selected=selected===n.id?null:n.id;remember(selected);refresh();
    };
    g.onkeydown=e=>{if(e.key==="Enter"||e.key===" "){e.preventDefault();g.onclick();}};
  }
  geometry();
  function refresh(){
    const focus=nodeById.get(hover||selected);
    const active=new Set(),shown=[];
    for(const e of edges){
      const visible=order.get(e)<index;
      const hot=e===current||Boolean(focus&&(e.a===focus||e.b===focus));
      e.el.style.visibility=visible?"visible":"hidden";
      e.el.classList.toggle("br-hot",hot);
      e.el.classList.toggle("br-dim",Boolean(focus&&!hot));
      if(visible){shown.push(e);active.add(e.a);active.add(e.b);}
    }
    const group=focus?new Set([focus,...shown.filter(e=>e.a===focus||e.b===focus).flatMap(e=>[e.a,e.b])]):null;
    for(const n of nodes){
      const visible=active.has(n);
      const hot=n===focus||current?.a===n||current?.b===n;
      n.el.style.visibility=visible?"visible":"hidden";
      n.el.setAttribute("tabindex",visible?0:-1);
      n.el.setAttribute("aria-pressed",String(n.id===selected));
      n.el.classList.toggle("br-hot",hot);
      n.el.classList.toggle("br-dim",Boolean(group&&!group.has(n)));
      n.el.classList.toggle("br-label",hot||view.s>1.3);
    }
    stage.classList.toggle("br-replaying",playing||index<edges.length);
    empty.hidden=Boolean(edges.length);
    empty.textContent="No connections yet.";
  }
  function applyView(){scene.setAttribute("transform","translate("+view.x+" "+view.y+") scale("+view.s+")");refresh();}
  function zoom(f,p={x:w/2,y:h/2}){
    const s=Math.max(.48,Math.min(5,view.s*f)),k=s/view.s;
    view={x:p.x-(p.x-view.x)*k,y:p.y-(p.y-view.y)*k,s};applyView();
  }
  const point=e=>new DOMPoint(e.clientX,e.clientY).matrixTransform(graph.getScreenCTM().inverse());
  graph.addEventListener("wheel",e=>{
    if(!e.altKey||e.ctrlKey||e.metaKey||!e.cancelable)return;
    e.preventDefault();
    const delta=e.deltaMode===1?e.deltaY*16:e.deltaMode===2?e.deltaY*h:e.deltaY;
    zoom(Math.exp(-Math.max(-240,Math.min(240,delta))*.0018),point(e));
  },{passive:false});
  graph.onpointerdown=e=>{
    if(e.button!==0||drag)return;
    const hit=e.target.closest("[data-node]");
    drag={id:e.pointerId,start:point(e),node:nodeById.get(hit?.dataset.node),target:hit||graph,moved:false};
    if(drag.node)arrivals.delete(drag.node);
    drag.origin=drag.node?{x:drag.node.x,y:drag.node.y}:{x:view.x,y:view.y};
  };
  graph.onpointermove=e=>{
    if(!drag||drag.id!==e.pointerId)return;
    const p=point(e),dx=p.x-drag.start.x,dy=p.y-drag.start.y;
    if(!drag.moved&&Math.hypot(dx,dy)<4)return;
    if(!drag.moved){drag.moved=true;drag.target.setPointerCapture(e.pointerId);stage.classList.add("br-grabbing");}
    if(drag.node){
      drag.node.x=drag.origin.x+dx/view.s;drag.node.y=drag.origin.y+dy/view.s;geometry([drag.node]);
    }else{
      view.x=drag.origin.x+dx;view.y=drag.origin.y+dy;applyView();
    }
  };
  function end(e){
    if(drag?.id!==e.pointerId)return;
    suppressClick=drag.moved;drag=null;stage.classList.remove("br-grabbing");
    if(suppressClick)setTimeout(()=>{suppressClick=false;},0);
  }
  graph.onpointerup=graph.onpointercancel=graph.onlostpointercapture=end;
  graph.onkeydown=e=>{
    const dirs={ArrowLeft:[1,0],ArrowRight:[-1,0],ArrowUp:[0,1],ArrowDown:[0,-1]};
    if(dirs[e.key]){
      e.preventDefault();const [x,y]=dirs[e.key],distance=e.shiftKey?80:30;
      view.x+=x*distance;view.y+=y*distance;applyView();
    }else if(["+","=","-"].includes(e.key)){e.preventDefault();zoom(e.key==="-"?.8:1.25);}
    else if(e.key==="Escape"){selected=null;remember(null);hover=null;current=null;refresh();}
  };
  const play=btn("▶︎","Play graph",()=>{if(playing){pause();finishArrivals();refresh();}else start();});
  function pause(){
    clearTimeout(timer);playing=false;
    play.textContent="▶︎";play.title="Play graph";play.setAttribute("aria-label","Play graph");
  }
  // Fade one connection per batch; newly visible nodes ease into place.
  function animateEdge(e){
    if(reduced.matches||!e)return;
    e.el.animate([{opacity:.15},{opacity:1}],{duration:pace.draw,easing:"ease-out"});
  }
  const homes=new Map(nodes.map(n=>[n,{x:n.x,y:n.y}]));
  function motionAllowed(){return onscreen&&!document.hidden&&!reduced.matches;}
  const arrivalMs=190, frameMs=33, maxMoving=16;
  function finishArrivals(){
    clearTimeout(moveTimer);moveTimer=0;
    const changed=[];
    for(const [node,{to}] of arrivals){
      if(drag?.node!==node){node.x=to.x;node.y=to.y;changed.push(node);}
    }
    arrivals.clear();
    if(changed.length&&stage.isConnected)geometry(changed);
  }
  function moveArrivals(){
    moveTimer=0;
    if(!stage.isConnected){arrivals.clear();return;}
    if(!motionAllowed()){finishArrivals();return;}
    const now=performance.now(),changed=[];
    for(const [node,{x,y,to,start}] of arrivals){
      if(drag?.node===node){arrivals.delete(node);continue;}
      const t=Math.min(1,(now-start)/arrivalMs);
      const ease=1-(1-t)**3;
      node.x=x+(to.x-x)*ease;node.y=y+(to.y-y)*ease;
      changed.push(node);
      if(t===1)arrivals.delete(node);
    }
    if(changed.length)geometry(changed);
    if(arrivals.size)moveTimer=setTimeout(moveArrivals,frameMs);
  }
  function revealNodes(batch){
    const now=performance.now(),changed=[],allowed=motionAllowed();
    for(const edge of batch)for(const node of [edge.a,edge.b]){
      if(seen.has(node))continue;
      seen.add(node);
      if(!allowed||arrivals.size>=maxMoving||drag?.node===node)continue;
      const to={x:node.x,y:node.y};
      const peer=edge.a===node?edge.b:edge.a;
      const towards=seen.has(peer)?peer:{x:w/2,y:h/2};
      const dx=towards.x-to.x,dy=towards.y-to.y,d=Math.hypot(dx,dy);
      if(d<5)continue;
      const offset=Math.min(46,d*.52)/d;
      node.x=to.x+dx*offset;node.y=to.y+dy*offset;
      arrivals.set(node,{x:node.x,y:node.y,to,start:now});
      changed.push(node);
    }
    if(changed.length)geometry(changed);
    if(arrivals.size&&!moveTimer)moveTimer=setTimeout(moveArrivals,frameMs);
  }
  const motionObserver=new IntersectionObserver(([entry])=>{
    onscreen=entry.isIntersecting;
    if(!onscreen)finishArrivals();
  });
  const visibility=()=>{if(!motionAllowed())finishArrivals();};
  motionObserver.observe(stage);
  document.addEventListener("visibilitychange",visibility);
  reduced.addEventListener("change",visibility);
  function resetMotion(){
    clearTimeout(finishTimer);
    finishArrivals();
    seen.clear();
    for(const n of nodes)Object.assign(n,homes.get(n));
    geometry();
    for(const a of graph.getAnimations({subtree:true}))a.cancel();
  }
  function dispose(){
    pause();
    finishArrivals();
    motionObserver.disconnect();
    document.removeEventListener("visibilitychange",visibility);
    reduced.removeEventListener("change",visibility);
    clearTimeout(finishTimer);
    for(const a of graph.getAnimations({subtree:true}))a.cancel();
  }
  function tick(){
    if(!stage.isConnected||!playing)return;
    const elapsed=performance.now()-replayStart;
    const due=Math.min(edges.length,resumeIndex+1+Math.max(0,Math.floor(elapsed/pace.step)));
    const batch=ordered.slice(index,due);
    if(batch.length){
      index=due;
      current=batch.at(-1);
      revealNodes(batch);
      if(index>=edges.length){
        pause();
        if(reduced.matches)current=null;
        else finishTimer=setTimeout(()=>{if(stage.isConnected){current=null;refresh();}},pace.draw);
      }
      refresh();
      animateEdge(current);
    }
    if(playing){
      const nextAt=replayStart+(index-resumeIndex)*pace.step;
      timer=setTimeout(tick,Math.max(33,nextAt-performance.now()));
    }
  }
  function start(){
    if(!edges.length)return;
    if(index===edges.length){index=0;resetMotion();}
    selected=null;remember(null);hover=null;current=null;
    for(const a of graph.getAnimations({subtree:true}))a.cancel();
    playing=true;play.textContent="Ⅱ";play.title="Pause graph";play.setAttribute("aria-label","Pause graph");
    resumeIndex=index;
    replayStart=performance.now()+pace.first;
    refresh();timer=setTimeout(tick,pace.first);
  }
  play.classList.add("button-primary","br-play");
  play.disabled=!edges.length;
  const empty=make("p",null,"br-empty");
  controls.append(make("small","Alt + wheel","br-zoom-hint"),btn("−","Zoom out",()=>zoom(.8)),btn("+","Zoom in",()=>zoom(1.25)),
    btn("⌂","Fit graph",()=>{view={x:0,y:0,s:1};applyView();}),
    btn("⤢","Toggle fullscreen",async()=>{
      try{if(document.fullscreenElement===stage)await document.exitFullscreen();else await stage.requestFullscreen();}
      catch{stage.classList.toggle("br-expanded");}
    }));
  stage.append(controls,play,empty);
  refresh();
  const sums=lab.hours.reduce(([a,b],[x,y])=>[a+x,b+y],[0,0]);
  const head=make("div",null,"br-caption");
  head.append(make("strong","Last 24 hours"),make("span",sums[0]+" attempts · "+sums[1]+" new examples"));
  wrap.append(head);
  const peak=Math.max(1,...lab.hours.flat()),unit=w/24;
  const bars=svg("svg",{viewBox:"0 0 "+w+" 100",role:"img","aria-label":"Hourly attempts in blue and new examples in mint"},wrap);
  for(const y of [10,42,74])svg("line",{x1:0,x2:w,y1:y,y2:y,stroke:"#bbd4ff","stroke-opacity":.13},bars);
  lab.hours.forEach((pair,i)=>{
    const group=svg("g",{},bars);
    svg("title",{},group,(24-i)+"–"+(23-i)+" h ago · "+pair[0]+" attempts · "+pair[1]+" new examples");
    svg("rect",{x:i*unit,y:0,width:unit,height:76,fill:"transparent"},group);
    pair.forEach((v,j)=>{
      const height=64*v/peak;
      svg("rect",{x:unit*(i+.1+j*.41),y:74-height,width:unit*.34,height,rx:2,fill:j?"#53e4c4":"#89acff"},group);
    });
  });
  for(let i=0;i<=4;i++)svg("text",{x:w*i/4,y:94,"text-anchor":i===0?"start":i===4?"end":"middle"},bars,i===4?"Now":"−"+(24-i*6)+"h");
  const key=make("div",null,"br-legend");key.append(make("span","Attempts","topic"),make("span","New examples","lesson"));wrap.append(key);
  return {element:wrap,dispose};
}
