import { renderSideAntSVG } from './sprites.js';
import { radio } from './buildmap.js';

const polar = (r, deg) => [r*Math.sin(deg*Math.PI/180), -r*Math.cos(deg*Math.PI/180)];
// A drafting grid keeps the handoff diagram readable as the crew grows.
function blueprint() {
  return `<defs>
    <pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse">
      <path d="M32 0H0V32" fill="none" stroke="#25533f" stroke-width="1"/>
      <path d="M14 16h4m-2 -2v4" stroke="#356b56"/>
    </pattern>
    <marker id="scope-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse" markerUnits="userSpaceOnUse">
      <path fill="#9ae7bb" d="M0 0L8 4L0 8L2 4Z"/>
    </marker>
  </defs>
  <rect x="-50%" y="-50%" width="100%" height="100%" fill="url(#grid)"/>`;
}

function layout(crew) {
  const positions = new Map([['coordinator',[0,0]]]);
  // Use concentric rings, leaving room for names between workers.
  let start=0, ring=0;
  while (start<crew.length) {
    const radius=186+ring*144;
    const count=Math.min(crew.length-start,Math.floor(2*Math.PI*radius/142));
    for (let i=0;i<count;i++) {
      positions.set(crew[start+i].name,polar(radius,i*360/count+(ring%2?15:0)));
    }
    start+=count;
    ring++;
  }
  return {positions,radius:244+Math.max(0,ring-1)*144};
}

function link(a,b,count,highlight,both,showCount) {
  const angle=Math.atan2(b[1]-a[1],b[0]-a[0]);
  const dx=Math.cos(angle), dy=Math.sin(angle);
  // End arrows just outside the rectangular worker cards.
  const edge=(x,y)=>Math.min(52/Math.abs(x), (y>0 ? 48 : 38)/Math.abs(y));
  const tail=edge(dx,dy), head=edge(-dx,-dy);
  const start=[a[0]+dx*tail,a[1]+dy*tail], end=[b[0]-dx*head,b[1]-dy*head];
  const color=highlight?'#98ffbd':'#65af90';
  const width=Math.min(4,1+Math.log2(count)*.8);
  return `<path d="M${start}L${end}" stroke="${color}" opacity="${highlight?1:.62}" stroke-width="${width}"
    marker-end="url(#scope-arrow)" ${both?'marker-start="url(#scope-arrow)"':''}/>
    ${showCount?`<text x="${(a[0]+b[0])/2}" y="${(a[1]+b[1])/2+4}" class="scope-label" fill="#c6ffdd">${count}</text>`:''}`;
}

export function buildConnections({members,visiblePosts,currentPost,activeSignals,mentions,hideInactive,escape}) {
  const counts=new Map(members.map(m=>[m.name,{sent:0,received:0}]));
  const links=new Map();
  let targets=[];
  for (const p of visiblePosts) {
    targets=[];
    if (!counts.has(p.sender)) continue;
    counts.get(p.sender).sent++;
    const names=p.mentions || [];
    targets=[...new Set(names.includes('all') ? counts.keys() : names)]
      .filter(n=>n!==p.sender && counts.has(n));
    for (const n of targets) {
      counts.get(n).received++;
      const key=[p.sender,n].sort().join('/');
      if (!links.has(key)) links.set(key,{from:p.sender,to:n,count:0,both:false});
      const edge=links.get(key);
      edge.count++;
      if (edge.from!==p.sender) edge.both=true;
    }
  }
  const visible=members.filter(m=>{
    const {sent,received}=counts.get(m.name);
    return !hideInactive || m.name==='coordinator' || (m.state!=='removed' && (sent || received));
  });
  const {positions,radius}=layout(visible.filter(m=>m.name!=='coordinator'));
  const sender=currentPost?.sender;
  const half=radius+34;
  let paths='', contacts='', roster='';
  for (const {from,to,count,both} of links.values()) {
    if (!positions.has(from) || !positions.has(to)) continue;
    const active=(from===sender && targets.includes(to)) || (to===sender && targets.includes(from));
    if (mentions) paths+=link(positions.get(from),positions.get(to),count,active,both,true);
    else if (!active) paths+=`<path d="M${positions.get(from)}L${positions.get(to)}" stroke="#70d69f" stroke-width="${Math.min(3,Math.sqrt(count))}" stroke-dasharray="3 6" opacity=".34"/>`;
  }
  if (!mentions && positions.has(sender)) {
    for (const n of targets) if (positions.has(n)) paths+=link(positions.get(sender), positions.get(n),1,true,false,false);
  }
  for (const m of visible) {
    const [x,y]=positions.get(m.name);
    const coordinator=m.name==='coordinator', tx=sender===m.name, rx=targets.includes(m.name);
    const color=tx?'#ffcd70':rx?'#8cffe0':coordinator?'#ffdf96':'#d0efde';
    const name=escape(m.name);
    const label=coordinator?'COORDINATOR':escape(m.name.length>13?m.name.slice(0,12)+'…':m.name);
    const width=coordinator?86:66;
    const {sent,received}=counts.get(m.name);
    const tag=tx?'OUT':rx?'IN':'';
    contacts+=`<g class="scope-contact" data-overview-member="${name}" transform="translate(${x} ${y})">
      <title>@${name} · ${sent} sent · ${received} received</title>
      <rect x="-48" y="-35" width="96" height="78" fill="transparent"/>
      <rect x="-49" y="-35" width="98" height="80" rx="12" fill="#081f17" stroke="#448564"/>
      ${tag?`<path d="M-34 -12V-22H-24M24 -22H34V-12M34 12V22H24M-24 22H-34V12" fill="none" stroke="${color}" stroke-width="2"/>
        <text y="-30" fill="${color}" class="scope-label">${tag}</text>`:''}
      <g transform="translate(${-width/2} ${-width*.32})">
        ${renderSideAntSVG(m.name,{width,height:width*.62,role:m.role,state:m.state,antennaSignal:activeSignals[m.name]})}
      </g>
      <text class="scope-label" y="36" fill="${color}">${label}</text>
    </g>`;
    roster+=`<button class="scope-worker" data-overview-member="${name}" style="color:${color}" title="View @${name} in Overview">
      ${renderSideAntSVG(m.name,{width:36,height:26,state:m.state,role:m.role,antennaSignal:activeSignals[m.name]})}
      <span>@${name}</span><b>${tag}</b><span>${sent}</span><span>${received}</span></button>`;
  }
  return {
    svg:`<svg class="connections" viewBox="-${half} -${half} ${half*2} ${half*2}" style="min-width:${radius===244?"0":half*1.65+"px"}" text-anchor="middle" aria-label="Team conversations">
      ${blueprint()}${paths}${contacts}${radio(currentPost,positions,activeSignals)}
    </svg>`,
    roster
  };
}
