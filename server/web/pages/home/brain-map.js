const svg=(tag,attrs,parent,text)=>{
  const el=document.createElementNS("http://www.w3.org/2000/svg",tag);
  for(const [k,v] of Object.entries(attrs))el.setAttribute(k,v);
  if(text!=null)el.textContent=text;
  parent.append(el);
  return el;
};

function layout(nodes,edges,w,h){
  const clamp=(v,a,b)=>Math.max(a,Math.min(v,b));
  for(let i=0;i<130;i++){
    for(const n of nodes){
      n.dx=(w/2-n.x)*.028;n.dy=(h/2-n.y)*.035;
    }
    function push(a,b,force){
      let dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy)||1;
      const f=force(d)/d;
      a.dx+=dx*f;a.dy+=dy*f;b.dx-=dx*f;b.dy-=dy*f;
    }
    for(const [i,a] of nodes.entries())for(const b of nodes.slice(0,i)){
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
  const first=55, settle=650, cap=10000, frameMargin=150;
  const step=Math.min(365,(cap-first-settle-frameMargin)/Math.max(1,count-1));
  return {first,step,settle,draw:Math.min(250,Math.max(32,step*.82))};
}

export function charts(body,lab,make,selected,remember,motion={live:false}){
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
  let frame=0;
  const activeNodes=new Set();
  let view={x:0,y:0,s:1},hover=null,index=edges.length,current=null,playing=false,timer,drag,suppressClick=false;
  selected=nodeById.has(selected)?selected:null;
  function geometry(){
    for(const {a,b,el} of edges){
      el.setAttribute("x1",a.x);el.setAttribute("y1",a.y);
      el.setAttribute("x2",b.x);el.setAttribute("y2",b.y);
    }
    for(const n of nodes)n.el.setAttribute("transform","translate("+n.x+" "+n.y+")");
  }
  for(const e of edges){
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
      pause();current=null;selected=selected===n.id?null:n.id;remember(selected);refresh();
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
    drag.origin=drag.node?{x:drag.node.x,y:drag.node.y}:{x:view.x,y:view.y};
  };
  graph.onpointermove=e=>{
    if(!drag||drag.id!==e.pointerId)return;
    const p=point(e),dx=p.x-drag.start.x,dy=p.y-drag.start.y;
    if(!drag.moved&&Math.hypot(dx,dy)<4)return;
    if(!drag.moved){drag.moved=true;drag.target.setPointerCapture(e.pointerId);stage.classList.add("br-grabbing");}
    if(drag.node){
      drag.node.x=drag.origin.x+dx/view.s;drag.node.y=drag.origin.y+dy/view.s;geometry();
    }else{
      view.x=drag.origin.x+dx;view.y=drag.origin.y+dy;applyView();
    }
  };
  function end(e){
    if(drag?.id!==e.pointerId)return;
    if(drag.moved&&drag.node&&drift.has(drag.node)){
      const a=drift.get(drag.node);a.x+=drag.node.x-a.lastX;a.y+=drag.node.y-a.lastY;
    }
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
  const play=btn("▶︎","Play graph",()=>{if(playing){pause();cancelAnimationFrame(frame);frame=0;refresh();}else start();});
  function pause(){
    clearTimeout(timer);playing=false;
    play.textContent="▶︎";play.title="Play graph";play.setAttribute("aria-label","Play graph");
  }
  function animateEdge(e){
    if(reduced.matches||!e)return;
    for(const n of [e.a,e.b])n.el.querySelector(".br-point").animate([{opacity:.25},{opacity:1}],{duration:pace.draw});
    if(e.similar){e.el.animate([{opacity:0},{opacity:1}],{duration:pace.draw});return;}
    e.el.setAttribute("pathLength",1);
    e.el.animate([{strokeDasharray:"1 1",strokeDashoffset:1},{strokeDasharray:"1 1",strokeDashoffset:0}],{duration:pace.draw});
  }
  const homes=new Map(nodes.map(n=>[n,{x:n.x,y:n.y}]));
  function resetMotion(){
    cancelAnimationFrame(frame);frame=0;activeNodes.clear();stopDrift();
    for(const n of nodes)Object.assign(n,homes.get(n),{vx:0,vy:0});
    for(const a of graph.getAnimations({subtree:true}))a.cancel();
  }
  function join(batch,step){
    for(const [offset,e] of batch.entries()){
      const attached=activeNodes.has(e.a)?e.a:activeNodes.has(e.b)?e.b:null;
      const angle=(step-batch.length+offset+1)*2.399963;
      const center=attached||{x:w/2,y:h/2};
      const origin={x:center.x,y:center.y};
      for(const [i,n] of [e.a,e.b].entries()){
        if(activeNodes.has(n))continue;
        activeNodes.add(n);
        const distance=attached?Math.min(170,w*.34):Math.min(115,w*.27);
        const direction=attached||i?1:-1;
        Object.assign(n,reduced.matches?homes.get(n):{
          x:Math.max(28,Math.min(w-28,origin.x+Math.cos(angle)*distance*direction)),
          y:Math.max(36,Math.min(h-36,origin.y+Math.sin(angle)*distance*direction))
        },{vx:0,vy:0});
      }
    }
    cancelAnimationFrame(frame);frame=0;
    if(reduced.matches)return;
    const visible=[...activeNodes],springs=ordered.slice(0,step);
    const settleBy=performance.now()+pace.settle;
    let then=performance.now(),carry=0;
    function advance(now){
      if(!stage.isConnected||reduced.matches){frame=0;return;}
      carry+=Math.min(50, Math.max(0,now-then));then=now;
      while(carry>=16){
        carry-=16;
        for(const n of visible){
          const home=homes.get(n);
          n.vx+=(home.x-n.x)*.005;
          n.vy+=(home.y-n.y)*.005;
        }
        for(const [i,a] of visible.entries())for(let j=0;j<i;j++){
          const b=visible[j],dx=b.x-a.x||.01,dy=b.y-a.y,d=Math.max(2,Math.hypot(dx,dy));
          const f=Math.min(5,2800/(d*d))/d;
          a.vx-=dx*f;a.vy-=dy*f;b.vx+=dx*f;b.vy+=dy*f;
        }
        for(const {a,b,similar} of springs){
          const dx=b.x-a.x,dy=b.y-a.y,d=Math.max(1,Math.hypot(dx,dy));
          const f=(d-Math.min(w*.23,104))*(similar?.013:.037)/d;
          a.vx+=dx*f;a.vy+=dy*f;b.vx-=dx*f;b.vy-=dy*f;
        }
        for(const n of visible){
          if(drag?.node===n){n.vx=n.vy=0;continue;}
          n.vx*=.83;n.vy*=.83;
          n.x=Math.max(28,Math.min(w-28,n.x+n.vx));
          n.y=Math.max(36,Math.min(h-36,n.y+n.vy));
        }
      }
      geometry();
      frame=now<settleBy?requestAnimationFrame(advance):0;
      if(!frame&&index===edges.length&&motion.live){current=null;refresh();startDrift();}
    }
    frame=requestAnimationFrame(advance);
  }
  // After replay, float a few pixels around the settled graph. No force solver
  // runs in this state; stop drawing when the graph is offscreen.
  const drift=new Map();
  let floatFrame=0,lastFloat=0,floatTime=0,onscreen=false;
  const canFloat=()=>onscreen&&!document.hidden&&!reduced.matches&&motion.live&&drift.size>0;
  function scheduleDrift(){
    if(!floatFrame&&canFloat())floatFrame=requestAnimationFrame(float);
  }
  function stopFloatFrame(){
    cancelAnimationFrame(floatFrame);floatFrame=0;lastFloat=0;
  }
  function stopDrift(){
    stopFloatFrame();drift.clear();floatTime=0;
  }
  function float(now){
    floatFrame=0;
    if(!stage.isConnected||!canFloat()){lastFloat=0;return;}
    if(!lastFloat)lastFloat=now-34;
    if(now-lastFloat>=33){
      const dt=Math.min(45,now-lastFloat);lastFloat=now;
      if(!hover&&!drag){
        floatTime+=dt;
        const fade=Math.min(1,floatTime/850);
        for(const [n,a] of drift){
          n.x=a.lastX=a.x+fade*(Math.sin(floatTime/a.period+a.phase)-Math.sin(a.phase))*3.5;
          n.y=a.lastY=a.y+fade*(Math.cos(floatTime/(a.period*1.25)+a.phase)-Math.cos(a.phase))*2.8;
        }
        geometry();
      }
    }
    scheduleDrift();
  }
  function startDrift(){
    if(!edges.length)return;
    for(const [i,n] of nodes.entries())drift.set(n,{x:n.x,y:n.y,lastX:n.x,lastY:n.y,phase:i*2.399963,period:440+i%7*39});
    scheduleDrift();
  }
  const observer=new IntersectionObserver(([entry])=>{
    onscreen=entry.isIntersecting;
    if(!onscreen)stopFloatFrame();else scheduleDrift();
  });
  const visibility=()=>{if(canFloat())scheduleDrift();else stopFloatFrame();};
  observer.observe(stage);
  document.addEventListener("visibilitychange",visibility);
  reduced.addEventListener("change",visibility);
  function dispose(){
    pause();resetMotion();observer.disconnect();
    document.removeEventListener("visibilitychange",visibility);
    reduced.removeEventListener("change",visibility);
  }
  function tick(){
    if(!stage.isConnected||!playing)return;
    const elapsed=performance.now()-replayStart;
    const due=Math.min(edges.length,resumeIndex+1+Math.max(0,Math.floor(elapsed/pace.step)));
    const batch=ordered.slice(index,due);
    if(batch.length){
      index=due;
      current=batch.at(-1);
      join(batch,index);
      if(index>=edges.length){
        motion.live=true;
        pause();
        if(reduced.matches)current=null;
      }
      geometry();refresh();
      if(batch.length<=12)for(const edge of batch)animateEdge(edge);
      else animateEdge(current);
    }
    if(playing){
      const nextAt=replayStart+(index-resumeIndex)*pace.step;
      timer=setTimeout(tick,Math.max(1,nextAt-performance.now()));
    }
  }
  function start(){
    if(!edges.length)return;
    if(index===edges.length){index=0;motion.live=false;resetMotion();}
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
  if(motion.live)startDrift();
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
