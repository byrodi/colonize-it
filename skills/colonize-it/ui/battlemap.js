import {renderSideAntSVG, renderAnthillSVG, renderFlagSVG, renderFlareSVG} from './sprites.js';

const colors = {Captured:'#66e5aa', Stalled:'#ff8173', Deployed:'#ffbf59', Fog:'#c6d9ed', Explored:'#a7ccea'};
const rowHeight = 186;

function terrain(w,h) {
  // A fixed seed keeps the forest still across live updates.
  let seed = 41;
  const random = n => Math.floor(((seed = seed * 16807 % 2147483647) / 2147483647) * n);
  let ground = '', trees = '', river = 'M610 -24', bridges = '';
  for (let i=0; i<h*w/1000; i++) {
    const x=random(w), y=random(h);
    ground += `<path fill="${i%2?'#203b36':'#132d2b'}" d="M${x} ${y}h12v3h-12z"/>`;
    if (i%2 || Math.abs(x-610)<54) continue;
    const shade = ['#214b40','#29584a','#1c4037'][random(3)];
    trees += `<use href="#map-pine" x="${x}" y="${y}" color="${shade}"/>`;
  }
  for (let y=0; y<h; y+=rowHeight) {
    river += ` V${y+8}l-24 24v24l24 24v30l18 18v12l-18 18`;
    bridges += `<g transform="translate(610 ${y+80})">
      <path d="M-25 -9H25V9H-25Z" fill="#382f29"/>
      <path d="M-23 0H25" stroke="#836544" stroke-width="16" stroke-dasharray="5 2"/>
      <path d="M-26 -7H26M-26 7H26" stroke="#bea276" stroke-width="2"/>
    </g>`;
  }
  return `<defs>
    <g id="map-pine">
      <path fill="#102423" d="M-10 3H10V7H-10ZM-2 0H2V5H-2Z"/>
      <path fill="currentColor" d="M-9 2V-2H-6V-6H-4V-10H-2V-15H2V-10H4V-6H6V-2H9V2Z"/>
      <path fill="#091e23" opacity=".45" d="M0 -12H2V-8H4V-4H6V0H9V3H0Z"/>
    </g>
    <radialGradient id="clearing"><stop stop-color="#122323"/><stop offset=".6" stop-color="#122323" stop-opacity=".94"/><stop offset="1" stop-color="#122323" stop-opacity="0"/></radialGradient>
    <radialGradient id="mist"><stop stop-color="#bad0e6" stop-opacity=".85"/><stop offset=".6" stop-color="#8ba1bc" stop-opacity=".68"/><stop offset="1" stop-color="#8199b7" stop-opacity="0"/></radialGradient>
  </defs>
  <rect width="100%" height="100%" fill="#19332f"/>${ground}${trees}
  <g fill="none" stroke-linejoin="bevel">
    <path d="${river}V${h}" stroke="#0f2126" stroke-width="38"/>
    <path d="${river}V${h}" stroke="#245367" stroke-width="28"/>
    <path d="${river}V${h}" stroke="#38788a" stroke-dasharray="10 19" stroke-width="3"/>
  </g>${bridges}`;
}

// Add a column, then a row. Appending assignments never relocates earlier sectors.
function cell(i) {
  if (i < 4) return [i%2, Math.floor(i/2)];
  const side = Math.floor(Math.sqrt(i));
  const offset = i-side*side;
  return offset < side ? [side,offset] : [offset-side,side];
}

const previous = new Map();
function sight(site, path) {
  const {s,x,y} = site;
  const now = performance.now();
  const old = previous.get(s.id);
  const hidden = s.status === 'Fog';
  const start = old?.hidden && !hidden ? now : old?.start;
  previous.set(s.id,{hidden,start});
  if (hidden) return '';
  // Continue an opening animation through SSE refreshes and filter changes.
  const opening = start != null && now-start < 1500 ? `class="open-ground" style="animation-delay:-${now-start}ms"` : '';
  return `<g stroke="black" stroke-linecap="round" stroke-linejoin="round" fill="none">
      <path d="${path}" stroke-width="92" opacity=".18"/>
      <path d="${path}" stroke-width="64" opacity=".45"/>
      <path d="${path}" stroke-width="36"/>
    </g>
    <g transform="translate(${x} ${y+8})">
      <ellipse ${opening} rx="223" ry="130" fill="url(#scouted)"/>
    </g>`;
}

function fog(w,h,mid,clearings) {
  // One visibility mask for the whole field. Unexplored terrain continues past the last target.
  return `<defs>
    <radialGradient id="scouted">
      <stop offset=".52" stop-color="black"/>
      <stop offset=".72" stop-color="black" stop-opacity=".85"/>
      <stop offset="1" stop-color="black" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="frontier" gradientUnits="userSpaceOnUse" x1="120" x2="300">
      <stop stop-color="black"/><stop offset="1" stop-color="white"/>
    </linearGradient>
    <linearGradient id="haze" x2="1" y2=".35">
      <stop stop-color="#526a82"/><stop offset="1" stop-color="#202f48"/>
    </linearGradient>
    <filter id="soft-edge" color-interpolation-filters="sRGB">
      <feGaussianBlur stdDeviation="9"/>
    </filter>
    <mask id="visibility" maskUnits="userSpaceOnUse" x="0" y="0" width="${w}" height="${h}">
      <rect width="100%" height="100%" fill="url(#frontier)"/>
      <ellipse cx="113" cy="${mid}" rx="235" ry="187" fill="url(#scouted)"/>
      <g filter="url(#soft-edge)">${clearings}</g>
    </mask>
  </defs>
  <g class="map-fog" mask="url(#visibility)" pointer-events="none">
    <rect width="100%" height="100%" fill="url(#haze)" opacity=".96"/>
    ${[0,1,2].map(layer=>{
      const cols = Math.ceil(w/110)+2;
      const banks = Array.from({length:cols*(Math.ceil(h/112)+1)},(_,i)=>{
        const k = i+layer*173;
        const x = (i%cols)*110-48+Math.round(46*Math.sin(k*17));
        const y = Math.floor(i/cols)*112+Math.round(45*Math.cos(k*11))+layer*19;
        return `<ellipse cx="${x}" cy="${y}" rx="${83+k%5*21}" ry="${38+k%7*7}" fill="url(#mist)" opacity="${.15+(k%4)*.06}"/>`;
      }).join('');
      return `<g class="mist-bank" style="animation-delay:-${layer*5}s">${banks}</g>`;
    }).join('')}
  </g>`;
}

function unknown() {
  return `<g pointer-events="none">
    <g transform="translate(-2 -15) scale(1.2)" color="#c6d9ed" opacity=".20">${renderAnthillSVG()}</g>
    <path fill="#eff7ff" stroke="#334764" stroke-width="3" paint-order="stroke"
      d="M-8 -36h4v-4h10v4h4v9h-4v4h-4v4h-5v-7h4v-4h4v-5h-8v4h-5zM-3 -16h5v5h-5z"/>
  </g>`;
}

export function radio(post, positions, active) {
  if (!post || !active[post.sender] || !positions.has(post.sender)) return '';
  const [x,y] = positions.get(post.sender);
  const targets = new Set(post.mentions || []);
  if (targets.has('all')) for (const name of positions.keys()) targets.add(name);
  targets.delete(post.sender);
  return [...targets].filter(n=>positions.has(n)).map(name=>{
    const [tx,ty] = positions.get(name);
    const length = Math.hypot(tx-x,ty-y);
    const angle = Math.atan2(ty-y,tx-x)*180/Math.PI;
    const waves = [0,1,2,3,4].map(i=>`<g class="radio-wave" style="--delay:${i*85}ms">
      <path d="M-7 -16Q7 0 -7 16" stroke="#6deaff" stroke-width="5" opacity=".28"/>
      <path d="M-7 -16Q7 0 -7 16" stroke="#ddfbff" stroke-width="2"/>
    </g>`).join('');
    return `<g class="radio-link" pointer-events="none" fill="none" shape-rendering="geometricPrecision">
      <g transform="translate(${x} ${y}) rotate(${angle})" style="--reach:${length}px">${waves}</g>
      <g transform="translate(${tx} ${ty})" stroke="#9effee" stroke-width="2">
        <circle class="radio-receive" r="20"/><circle class="radio-receive" r="20" style="animation-delay:1.28s"/>
      </g>
    </g>`;
  }).join('');
}

function caption(title, status, color, escape) {
  const name = title.length > 30 ? title.slice(0,29)+'…' : title;
  return `<g class="map-caption" text-anchor="middle">
    <text y="47" fill="${color===colors.Fog?'#dfedfc':'#f3f8f6'}" font-size="16" font-weight="700">${escape(name)}</text>
    <text y="65" fill="${color}" font-size="12" font-weight="700" letter-spacing="1.2">${status}</text>
  </g>`;
}

export function battleMap(sectors, members, posts, escape, activeSignals = {}, selected) {
  const grid = sectors.map((s,i)=>{
    const [col,row] = cell(i);
    return {s,col,row,x:420+col*360,y:80+rowHeight*row};
  });
  const w = Math.max(1040,...grid.map(site=>site.x+260));
  const h = Math.max(2,...grid.map(site=>site.row+1))*rowHeight;
  const mid = h/2;
  const ids = new Set(sectors.map(s=>s.id));
  for (const id of previous.keys()) if (!ids.has(id)) previous.delete(id);
  const army = members.filter(m=>m.role!=='general' && m.state!=='retired');
  const positions = new Map([['general',[184,mid-15]]]);
  const explored = new Set(grid.filter(({s})=>s.status!=='Fog').map(({col,row})=>`${col},${row}`));
  let routes='', sites='', markers='', clearings='';
  grid.forEach((site,i)=>{
    const {x,y,col,row,s} = site;
    const color = colors[s.status];
    const hidden = s.status==='Fog';
    const units = army.filter(m=>s.taskNames.includes(m.name))
      .sort((a,b)=>Number(b.state==='deployed')-Number(a.state==='deployed'));
    // Connect to an explored neighbour or bypass unopened cells between rows.
    let path = `M195 ${mid}H222L280 ${y}H${x-50}`;
    if (col && explored.has(`${col-1},${row}`)) {
      path = `M${x-300} ${y}H${x-50}`;
    } else if (col) {
      const lane = y-72;
      path = `M195 ${mid}H222L270 ${lane}H${x-135}L${x-65} ${y}`;
    }
    clearings += sight(site,path);
    if (!hidden) routes += `<path d="${path}" stroke="${color}" fill="none" stroke-width="2" opacity=".52" stroke-dasharray="5 8"/>`;
    let ants='';
    units.forEach((m,j)=>{
      const front = j%2===0;
      const dx = front ? -66 : -115;
      const dy = (units.length>2 ? -46 : -18) + Math.floor(j/2)*36;
      positions.set(m.name,j<4 ? [x+dx+35,y+dy+14] : [x,y]);
      if (j<4) ants += `<g transform="translate(${dx} ${dy})">
        ${renderSideAntSVG(m.name,{width:front?66:48,height:42,showZ:false,state:m.state,antennaSignal:activeSignals[m.name],facing:'right'})}
        <rect data-filter-team="${escape(m.name)}" width="${front?57:44}" height="42" fill="transparent">
          <title>@${escape(m.name)} · ${m.tier}</title>
        </rect>
      </g>`;
    });
    const landmark = s.status==='Stalled'?renderFlareSVG():s.status==='Captured'?renderFlagSVG():'';
    const status = hidden ? 'UNEXPLORED' : s.status.toUpperCase();
    sites += `<g transform="translate(${x} ${y})">
      <ellipse cy="10" rx="157" ry="87" fill="url(#clearing)"/>
      <g transform="translate(-2 -15) scale(1.2)" color="${color}">
        ${renderAnthillSVG()}
        <g transform="translate(26 -1)">${landmark}</g>
      </g>
      ${hidden ? ants : ''}
    </g>`;
    markers += `<g transform="translate(${x} ${y})">
      ${hidden ? unknown() : ''}
      <g data-zone="${i}" class="${selected===s.id?'is-selected':''}" color="${color}">
        <title>${escape(s.title)} · ${status} · ${s.capturedCount}/${s.totalCount}</title>
        <rect x="-136" y="-55" width="272" height="130" fill="transparent"/>
        ${caption(s.title,status+' · '+s.capturedCount+'/'+s.totalCount,color,escape)}
      </g>
      ${hidden ? '' : ants}

    </g>`;
  });
  const captured = sectors.filter(s=>s.status==='Captured').length;
  return `<div class="battle">
    <div class="map-viewport"><svg style="--map-width:${Math.round(w*.74)}px" viewBox="0 0 ${w} ${h}" shape-rendering="crispEdges" aria-label="Battle map">
    ${terrain(w,h)}${routes}
    <g transform="translate(113 ${mid})" color="#e5a450" data-filter-team="all">
      <ellipse rx="142" ry="99" fill="url(#clearing)"/>
      <g transform="translate(-84 -40)">${renderAnthillSVG(true)}</g>
      <g transform="translate(-4 -41)">${renderSideAntSVG('general',{width:96,height:72,facing:'right',state:'idle',antennaSignal:activeSignals.general,showZ:false})}</g>
      <text class="map-caption" y="46" text-anchor="middle" font-size="15" font-weight="bold" fill="#ffda83">HQ / GENERAL</text>
      <text class="map-caption" y="65" text-anchor="middle" font-size="12" font-weight="700" letter-spacing="1" fill="${colors.Captured}">${captured}/${sectors.length} SECTORS CAPTURED</text>
    </g>
    ${sites}${fog(w,h,mid,clearings)}${markers}${radio(posts.at(-1),positions,activeSignals)}</svg></div></div>`;
}
