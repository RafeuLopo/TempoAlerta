import { useState } from "react";
import { dataCurta, numero } from "../formato.js";

const A = 200;
const M = { e: 40, d: 10, t: 10, b: 22 };

export default function GraficoLinhas({ datas, series, marcada, largura: L = 420 }) {
  const [sobre, setSobre] = useState(null);
  const maximo = Math.max(1, ...series.flatMap((s) => s.valores.map((v) => v ?? 0)));
  const n = datas.length;
  const x = (i) => M.e + (i * (L - M.e - M.d)) / Math.max(1, n - 1);
  const y = (v) => A - M.b - (v * (A - M.b - M.t)) / maximo;
  const foco = sobre ?? datas.indexOf(marcada);

  const mover = (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    const posicao = ((e.clientX - r.left) / r.width) * L;
    const i = Math.round(((posicao - M.e) / (L - M.e - M.d)) * (n - 1));
    setSobre(Math.min(n - 1, Math.max(0, i)));
  };

  return (
    <figure className="grafico">
      <figcaption>
        {series.map((s) => (
          <span key={s.nome}>
            <i style={{ background: s.cor }} />
            {s.nome} {foco >= 0 && <b>{numero(s.valores[foco])}</b>}
          </span>
        ))}
        <span className="quando">{foco >= 0 ? dataCurta(datas[foco]) : ""}</span>
      </figcaption>
      <svg viewBox={`0 0 ${L} ${A}`} onMouseMove={mover} onMouseLeave={() => setSobre(null)}>
        {[0, 0.5, 1].map((f) => (
          <g key={f}>
            <line x1={M.e} x2={L - M.d} y1={y(f * maximo)} y2={y(f * maximo)} className="grade" />
            <text x={M.e - 6} y={y(f * maximo) + 3} textAnchor="end">
              {numero(f * maximo)}
            </text>
          </g>
        ))}
        {[0, n - 1].map((i) => (
          <text key={i} x={x(i)} y={A - 6} textAnchor={i ? "end" : "start"}>
            {dataCurta(datas[i])}
          </text>
        ))}
        {foco >= 0 && <line x1={x(foco)} x2={x(foco)} y1={M.t} y2={A - M.b} className="cursor" />}
        {series.map((s) => (
          <g key={s.nome}>
            <polyline
              fill="none"
              stroke={s.cor}
              strokeWidth="2"
              strokeLinejoin="round"
              points={s.valores.map((v, i) => (v == null ? "" : `${x(i)},${y(v)}`)).join(" ")}
            />
            {foco >= 0 && s.valores[foco] != null && (
              <circle cx={x(foco)} cy={y(s.valores[foco])} r="4" fill={s.cor} className="ponto" />
            )}
          </g>
        ))}
      </svg>
    </figure>
  );
}
