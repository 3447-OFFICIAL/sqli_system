/** Design tokens. One graphite neutral ramp, one muted teal, and outcome colours that only mean outcomes. */
/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        paper: '#edeff0',
        surface: '#fbfcfc',
        ink: '#1b1f22',
        muted: '#4f575d',
        line: '#cdd3d6',
        graphite: { DEFAULT: '#22272b', light: '#2f363b', line: '#434b51', text: '#e8ecee', muted: '#a9b3b9' },
        teal: { DEFAULT: '#1c6663', dark: '#144c4a', soft: '#d6e7e5', bright: '#86c7c0' },
        attack: { DEFAULT: '#962f22', soft: '#f3dcd8' },
        warn: { DEFAULT: '#704b00', soft: '#f1e4c3' },
        safe: { DEFAULT: '#2a5a32', soft: '#d9e9da' },
      },
      fontFamily: {
        sans: ['"Schibsted Grotesk Variable"', 'system-ui', 'sans-serif'],
        mono: ['"IBM Plex Mono"', 'ui-monospace', 'monospace'],
      },
    },
  },
  plugins: [],
};
