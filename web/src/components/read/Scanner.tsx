// The barcode gun beside the photo, sweeping its laser down and up it while
// the model reads. app.css animates it; Photo places it over the photo.
import { forwardRef } from "react";

export const Scanner = forwardRef<HTMLDivElement>(function Scanner(_, ref) {
  return (
    <div className="scanner" ref={ref} aria-hidden="true">
      <div className="scan-area"><div className="scan-trail" /><div className="scan-carriage"><div className="scan-glow" /></div></div>
      <div className="scan-carriage">
        <div className="scan-fan" />
        <div className="scan-beam" />
        <svg className="scan-gun" viewBox="0 0 110 132">
          <defs>
            <linearGradient id="gunBody" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" stopColor="#4a463f" /><stop offset=".45" stopColor="#2a2824" /><stop offset="1" stopColor="#141311" />
            </linearGradient>
            <linearGradient id="gunGrip" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0" stopColor="#1b1a17" /><stop offset=".5" stopColor="#2e2c27" /><stop offset="1" stopColor="#141311" />
            </linearGradient>
          </defs>
          {/* grip, trigger, then the head that holds the window */}
          <path d="M62 50 L88 50 L101 118 Q103 128 93 128 L80 128 Q73 128 72 121 Z" fill="url(#gunGrip)" />
          <path d="M88 60 L96 98 Q97 104 92 104" fill="none" stroke="#0e0d0b" strokeWidth={2} opacity={0.6} />
          <path d="M54 52 Q50 66 57 74 Q61 70 61 52 Z" fill="#1d1c19" />
          <path d="M12 10 L90 18 Q106 20 106 34 L106 42 Q106 56 90 56 L12 54 Q6 54 6 48 L6 16 Q6 10 12 10 Z" fill="url(#gunBody)" />
          <path d="M14 12.5 L89 20" stroke="rgba(255,255,255,.18)" strokeWidth={1.5} strokeLinecap="round" />
          <rect className="window" x="2" y="15" width="7" height="34" rx="2.5" fill="#ff3b1f" />
          <rect x="2" y="15" width="7" height="34" rx="2.5" fill="none" stroke="#5a0d05" strokeWidth={1} />
          <circle className="led" cx="80" cy="30" r="2.6" fill="#ff3b1f" />
          <text x="30" y="38" fontFamily="Instrument Serif, Georgia, serif" fontStyle="italic" fontSize="13" fill="#8f897c">talão</text>
        </svg>
      </div>
    </div>
  );
});
