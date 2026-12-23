/** The name, ringed the way a picture editor rings a frame on a contact sheet. */
export function Mark() {
  return (
    <span className="mark">
      <svg viewBox="0 0 34 26" aria-hidden="true">
        <rect x="8" y="7" width="18" height="12" />
        <path d="M4 16C-1 2 30-3 32.5 11 34 25 7 29 2 18" />
      </svg>
      Rightshelf
    </span>
  );
}

/** Strips of blank film on a light table, with one frame picked out. */
export function Strips() {
  const frames = [0, 1, 2, 3, 4];
  return (
    <svg viewBox="0 0 900 900" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      {[-40, 170, 380, 590, 800].map((y, row) => (
        <g key={y} transform={`rotate(-4 450 450) translate(${row % 2 ? -70 : -20} ${y})`}>
          <rect className="strip" width="1100" height="178" />
          {frames.map((i) => <rect key={i} className="strip-frame" x={14 + i * 212} y="26" width="200" height="126" />)}
        </g>
      ))}
      <path className="ring-path" transform="translate(54 6)" d="M352 470C318 330 560 300 604 392 650 510 420 556 344 494 300 440 380 360 470 348" />
    </svg>
  );
}
