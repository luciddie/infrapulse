import {useRef, useState} from 'react';
import type {PointerEvent, KeyboardEvent} from 'react';
import {NODE_WIDTH, NODE_HEIGHT} from './layout';
import type {GraphLayout, LayoutNode} from './layout';
import type {TopologyLink, LinkStatus} from './types';
import './topology.css';

const colors: Record<LinkStatus, string> = {
  corroborated: '#8dd47e', one_sided: '#d2b778', unresolved: '#a5b4fc', stale: '#777780',
};

export function TopologyCanvas({graph, selected, onNode, onLink}: {
  graph: GraphLayout;
  selected: string | null;
  onNode: (node: LayoutNode) => void;
  onLink: (link: TopologyLink) => void;
}) {
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({x:0,y:0});
  const svg = useRef<SVGSVGElement>(null);
  const drag = useRef<{id:number; x:number; y:number; px:number; py:number} | null>(null);
  const nodes = new Map(graph.nodes.map(node => [node.key,node]));
  function scale(delta:number) {
    setZoom(value => Math.min(3,Math.max(0.2,value*delta)));
  }
  function start(e:PointerEvent<SVGSVGElement>) {
    if(e.button !== 0 || (e.target as Element).closest('[data-interactive]')) return;
    drag.current = {id:e.pointerId,x:e.clientX,y:e.clientY,px:pan.x,py:pan.y};
    e.currentTarget.setPointerCapture(e.pointerId);
  }
  function move(e:PointerEvent<SVGSVGElement>) {
    const d=drag.current;
    if(!d || d.id!==e.pointerId) return;
    const matrix=svg.current?.getScreenCTM();
    if(!matrix || !matrix.a || !matrix.d) return;
    setPan({x:d.px+(e.clientX-d.x)/matrix.a,y:d.py+(e.clientY-d.y)/matrix.d});
  }
  function stop(e:PointerEvent<SVGSVGElement>) {
    if(drag.current?.id===e.pointerId) drag.current=null;
  }
  function activate(e:KeyboardEvent<SVGGElement>, action:()=>void) {
    if(e.key==='Enter'||e.key===' '){e.preventDefault();action();}
  }
  return <section className="topology-canvas" aria-label="Network topology">
    <div className="topology-controls">
      <button onClick={()=>scale(1/1.25)} disabled={zoom<=0.2} aria-label="Zoom out">−</button>
      <span aria-live="polite">{Math.round(zoom*100)}%</span>
      <button onClick={()=>scale(1.25)} disabled={zoom>=3} aria-label="Zoom in">+</button>
      <button onClick={()=>{setZoom(1);setPan({x:0,y:0});}}>Fit / reset</button>
      <button aria-label="Pan left" onClick={()=>setPan(p=>({...p,x:p.x+80}))}>←</button>
      <button aria-label="Pan right" onClick={()=>setPan(p=>({...p,x:p.x-80}))}>→</button>
      <button aria-label="Pan up" onClick={()=>setPan(p=>({...p,y:p.y+80}))}>↑</button>
      <button aria-label="Pan down" onClick={()=>setPan(p=>({...p,y:p.y-80}))}>↓</button>
    </div>
    {!graph.nodes.length ? <p className="topology-empty">No topology observations available.</p> :
    <svg ref={svg} className="topology-svg" viewBox={`0 0 ${graph.width} ${graph.height}`}
      aria-label="Network graph" onPointerDown={start} onPointerMove={move}
      onPointerUp={stop} onPointerCancel={stop} onLostPointerCapture={stop}>
      <g transform={`translate(${pan.x} ${pan.y}) scale(${zoom})`}>
        {graph.edges.map(edge=>{
          const a=nodes.get(edge.source), b=nodes.get(edge.target);
          if(!a||!b)return null;
          const ax=a.x+NODE_WIDTH/2, ay=a.y+NODE_HEIGHT/2;
          const bx=b.x+NODE_WIDTH/2, by=b.y+NODE_HEIGHT/2;
          const dx=bx-ax,dy=by-ay,len=Math.hypot(dx,dy)||1;
          const offset=edge.lane*24;
          const path=`M ${ax} ${ay} Q ${(ax+bx)/2-dy/len*offset} ${(ay+by)/2+dx/len*offset} ${bx} ${by}`;
          const color=colors[edge.link.status]||colors.stale;
          return <g key={edge.link.id} data-interactive="true" role="button" tabIndex={0}
            aria-label={`Link ${a.label} to ${b.label}: ${edge.link.status}, ${edge.link.protocol}`}
            onClick={()=>onLink(edge.link)} onKeyDown={e=>activate(e,()=>onLink(edge.link))}>
            <title>{edge.link.source_interface+' → '+(edge.link.target_interface||edge.link.remote_port_id)+' · '+edge.link.protocol+' · '+edge.link.status}</title>
            <path d={path} fill="none" stroke="transparent" strokeWidth={14}/>
            <path d={path} fill="none" stroke={color} strokeWidth={2}
              strokeDasharray={edge.link.status==='corroborated'?undefined:'6 5'} pointerEvents="none"/>
          </g>;
        })}
        {graph.nodes.map(node=>{
          const active=selected===node.key;
          return <g key={node.key} data-interactive="true" role="button" tabIndex={0}
            aria-label={node.label} aria-pressed={active} transform={`translate(${node.x} ${node.y})`}
            onClick={()=>onNode(node)} onKeyDown={e=>activate(e,()=>onNode(node))}>
            <title>{node.label+(node.device?' · '+node.device.ip_address:' · Unresolved or missing inventory')}</title>
            <rect width={NODE_WIDTH} height={NODE_HEIGHT} rx={10} fill={active?'#303746':'#222226'}
              stroke={active?'#a4b9e8':node.device?'#52525b':'#d2b778'} strokeWidth={active?2:1}/>
            <circle cx={14} cy={20} r={4} fill={node.device?.status==='online'?'#8dd47e':node.device?.status==='offline'?'#f58a8a':'#777780'}/>
            <text x={25} y={24} className="topology-node-label">{node.label.length>20?node.label.slice(0,19)+'…':node.label}</text>
            <text x={14} y={46} className="topology-node-meta">{node.device?.ip_address||'Unresolved / missing inventory'}</text>
          </g>;
        })}
      </g>
    </svg>}
    <div className="topology-legend">{Object.entries(colors).map(([status,color])=>
      <span key={status}><i style={{background:color}}/>{status.replace('_',' ')}</span>)}</div>
  </section>;
}
