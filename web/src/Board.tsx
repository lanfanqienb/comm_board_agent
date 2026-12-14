// Isometric processor, copper tracks and vias, drawn on a 2:1 grid.
export function Board() {
  const paths = [
    "M27 -10H76L97 -31H165L189 -55H260",
    "M33 -2H92L114 -24H153L175 -2H226",
    "M27 6H105L124 25H176L192 9H244",
    "M23 14H76L106 44H166L195 73H234",
    "M22 22H53L98 67H136",
    "M16 -18H52L98 -64H143",
    "M20 -26H42L64 -48H82",
  ];
  return (
    <svg className="board" viewBox="0 0 560 180" aria-hidden>
      <defs>
        <linearGradient id="face" x2="1" y2="1">
          <stop stopColor="#62e2c8" />
          <stop offset="1" stopColor="#009786" />
        </linearGradient>
        <linearGradient id="edge">
          <stop stopColor="#116860" />
          <stop offset=".5" stopColor="#208e83" />
          <stop offset=".5" stopColor="#0a504d" />
          <stop offset="1" stopColor="#087367" />
        </linearGradient>
        <radialGradient id="glow">
          <stop stopColor="#6cdac5" stopOpacity=".37" />
          <stop offset="1" stopColor="#b2ede3" stopOpacity="0" />
        </radialGradient>
        <radialGradient id="fade">
          <stop offset=".35" stopColor="white" />
          <stop offset="1" stopColor="white" stopOpacity="0" />
        </radialGradient>
        <mask id="m">
          <rect width="560" height="180" fill="url(#fade)" />
        </mask>
        <pattern id="dots" width="13" height="13" patternUnits="userSpaceOnUse">
          <circle cx="1" cy="1" r=".95" fill="#a2c9c1" />
        </pattern>
        <path
          id="die"
          d="M-63 -3L-6 -32Q0 -35 6 -32L63 -3Q69 0 63 3L6 32Q0 35 -6 32L-63 3Q-69 0 -63 -3"
        />
      </defs>
      <g mask="url(#m)">
        <rect width="560" height="180" fill="url(#dots)" opacity=".7" />
        {[1, -1].map((sign) => (
          <g
            key={sign}
            transform={"translate(280 99) scale(" + sign + " 0.78)"}
            stroke="#6ac0b0"
            fill="none"
          >
            {paths.map((path, i) => {
              const [y, x] = path.split(" ").pop()!.split("H");
              return (
                <g key={i}>
                  <path d={path} />
                  <ellipse
                    cx={x}
                    cy={y}
                    rx="3"
                    ry="3.8"
                    strokeWidth="1.4"
                    fill="white"
                  />
                </g>
              );
            })}
            <circle cx="105" cy="6" r="3.4" fill="#0ab399" />
            <circle cx="76" cy="-10" r="2.8" fill="#0ab399" />
          </g>
        ))}
      </g>
      <ellipse cx="280" cy="117" rx="155" ry="63" fill="url(#glow)" />
      <g transform="translate(280 112)">
        <use
          href="#die"
          transform="scale(1.27)"
          fill="#cef2ea"
          stroke="#54b5a6"
          strokeWidth="0.8"
        />
        <use
          href="#die"
          transform="translate(0 -8) scale(1.25)"
          fill="#f2fffc"
          stroke="#4da99d"
        />
        {[1, -1].map((s) => (
          <g key={s} transform={"scale(" + s + " 1)"}>
            {Array.from({ length: 9 }, (_, i) => (
              <path
                key={i}
                transform={
                  "translate(" + (i * 6 + 5) + " " + (24 - i * 3) + ")"
                }
                d="M0 -10V1l10 5v4l6 3"
                fill="none"
                stroke="#35a999"
                strokeWidth="3.5"
              />
            ))}
          </g>
        ))}
        <path
          d="M-66 -29V-15Q-66 -12 -61 -10L-6 18Q0 21 6 18L61 -10Q66 -12 66 -15V-29"
          fill="url(#edge)"
        />
        <use href="#die" y="-29" fill="url(#face)" stroke="#017868" />
        <use
          href="#die"
          transform="translate(0 -29) scale(.86)"
          fill="none"
          stroke="white"
          opacity=".6"
        />
        <g
          transform="translate(0 -29) matrix(.9 .45 -.9 .45 0 0)"
          fill="none"
          stroke="white"
          strokeWidth="3.4"
          strokeLinecap="round"
        >
          <rect x="-14" y="-14" width="28" height="28" rx="5" />
          <path d="M-6 -20v6M6 -20v6M-6 14v6M6 14v6M-20 -6h6M-20 6h6M14 -6h6M14 6h6M-4 -3v6M4 -3v6" />
        </g>
      </g>
    </svg>
  );
}
