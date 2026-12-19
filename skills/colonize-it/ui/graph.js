import { renderSideAntSVG } from './sprites.js';
import { radio } from './battlemap.js';

const polar = (r, deg) => [r*Math.sin(deg*Math.PI/180), -r*Math.cos(deg*Math.PI/180)];
const repeat = (n, fn) => Array.from({length:n}, (_,i)=>fn(i)).join('');

function scope(radius) {
  const ticks = repeat(120,i=>`<path transform="rotate(${3*i})" d="M0 -${radius}v${i%10===0?13:i%5===0?8:4}" stroke="${i%5?'#356b56':'#83c6a1'}"/>`);
  const bearings = repeat(12,i=>{
    const [x,y] = polar(radius+15,i*30);
    return `<text x="${x}" y="${y+4}" fill="${i%3?'#7fb79c':'#bff8d8'}">${String(i*30).padStart(3,'0')}°</text>`;
  });
  const sweep = repeat(58,i=>`<path fill="#48ff89" opacity="${.003+i*.004}" d="M0 0L${polar(radius,i-58)}L${polar(radius,i-56.9)}Z"/>`);
  const rings = Math.round(radius/58);
  return `<defs>
    <pattern id="scope-grid" width="24" height="24" patternUnits="userSpaceOnUse">
      <path d="M24 0H0V24" fill="none" stroke="#25533f" stroke-opacity=".46"/>
    </pattern>
    <radialGradient id="scope-glass">
      <stop stop-color="#133d2c"/><stop offset=".86" stop-color="#08271c"/><stop offset="1" stop-color="#102f23"/>
    </radialGradient>
    <marker id="scope-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse" markerUnits="userSpaceOnUse">
      <path fill="#9ae7bb" d="M0 0L8 4L0 8L2 4Z"/>
    </marker>
  </defs>
  <circle r="${radius}" fill="url(#scope-glass)"/>
  <rect x="-50%" y="-50%" width="100%" height="100%" fill="url(#scope-grid)"/>
  <g stroke="#448564" fill="none">
    ${repeat(rings,i=>`<circle r="${radius*(i+1)/rings}" opacity="${i===rings-1?1:.52}"/>`)}
    ${repeat(6,i=>`<path transform="rotate(${i*30})" d="M0 -${radius}V${radius}" opacity=".54" stroke-dasharray="${i%3?'3 6':'none'}"/>`)}
  </g>
  ${ticks}${bearings}
  <g class="scope-sweep" style="animation-delay:-${performance.now()%8000}ms">
    ${sweep}<path d="M0 0V-${radius}" stroke="#78ffad" stroke-width="1.6"/>
  </g>`;
}

function layout(units) {
  const positions = new Map([['general',[0,0]]]);
  // Use concentric rings, leaving room for callsigns between contacts.
  let start=0, ring=0;
  while (start<units.length) {
    const radius=158+ring*112;
    const count=Math.min(units.length-start,Math.floor(2*Math.PI*radius/116));
    for (let i=0;i<count;i++) {
      positions.set(units[start+i].name,polar(radius,i*360/count+(ring%2?15:0)));
    }
    start+=count;
    ring++;
  }
  return {positions,radius:228+Math.max(0,ring-1)*112};
}

function link(a,b,count,highlight,both,showCount) {
  const angle=Math.atan2(b[1]-a[1],b[0]-a[0]);
  const dx=Math.cos(angle), dy=Math.sin(angle);
  const start=[a[0]+dx*44,a[1]+dy*44], end=[b[0]-dx*44,b[1]-dy*44];
  const color=highlight?'#98ffbd':'#65af90';
  const width=Math.min(4,1+Math.log2(count)*.8);
  return `<path d="M${start}L${end}" stroke="${color}" opacity="${highlight?1:.62}" stroke-width="${width}"
    marker-end="url(#scope-arrow)" ${both?'marker-start="url(#scope-arrow)"':''}/>
    ${showCount?`<text x="${(a[0]+b[0])/2}" y="${(a[1]+b[1])/2+4}" class="scope-label" fill="#c6ffdd">${count}</text>`:''}`;
}

export function buildRadar({members,visiblePosts,currentPost,activeSignals,mentions,hideInactive,escape}) {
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
    return !hideInactive || m.name==='general' || (m.state!=='retired' && (sent || received));
  });
  const {positions,radius}=layout(visible.filter(m=>m.name!=='general'));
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
    const queen=m.name==='general', tx=sender===m.name, rx=targets.includes(m.name);
    const color=tx?'#ffcd70':rx?'#8cffe0':queen?'#ffdf96':'#d0efde';
    const name=escape(m.name);
    const label=queen?'GENERAL':escape(m.name.length>13?m.name.slice(0,12)+'…':m.name);
    const width=queen?86:66;
    const {sent,received}=counts.get(m.name);
    const tag=tx?'TX':rx?'RX':'';
    contacts+=`<g class="scope-contact" data-overview-member="${name}" transform="translate(${x} ${y})">
      <title>@${name} · ${sent} sent · ${received} received</title>
      <rect x="-48" y="-35" width="96" height="78" fill="transparent"/>
      <circle r="32" fill="#081f17" opacity=".76"/>
      ${tag?`<path d="M-34 -12V-22H-24M24 -22H34V-12M34 12V22H24M-24 22H-34V12" fill="none" stroke="${color}" stroke-width="2"/>
        <text y="-30" fill="${color}" class="scope-label">${tag}</text>`:''}
      <g transform="translate(${-width/2} ${-width*.32})">
        ${renderSideAntSVG(m.name,{width,height:width*.62,role:m.role,showZ:false,state:m.state==='retired'?'retired':'idle',antennaSignal:activeSignals[m.name]})}
      </g>
      <text class="scope-label" y="36" fill="${color}">${label}</text>
    </g>`;
    roster+=`<button class="scope-unit" data-overview-member="${name}" style="color:${color}" title="View @${name} in Overview">
      ${renderSideAntSVG(m.name,{width:36,height:26,state:'idle',role:m.role,showZ:false})}
      <span>@${name}</span><b>${tag}</b><span>${sent}</span><span>${received}</span></button>`;
  }
  return {
    svg:`<svg class="radar" viewBox="-${half} -${half} ${half*2} ${half*2}" style="min-width:${radius===228?"0":half*1.65+"px"}" text-anchor="middle" aria-label="Radio traffic">
      ${scope(radius)}${paths}${contacts}${radio(currentPost,positions,activeSignals)}
    </svg>`,
    roster
  };
}
