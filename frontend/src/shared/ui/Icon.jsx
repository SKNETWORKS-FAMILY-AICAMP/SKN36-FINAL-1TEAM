const PATHS = {
  flask: <path d="M10 3h4M10 3v7l-5.6 8.2A1.8 1.8 0 0 0 5.9 21h12.2a1.8 1.8 0 0 0 1.5-2.8L14 10V3M7.8 14h8.4" />,
  doc: <path d="M7 3h7l5 5v13H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2ZM14 3v5h5M9 12h6m-6 4h6" />,
  folder: <path d="M3 6.5A1.5 1.5 0 0 1 4.5 5H9l2 2.5h8.5A1.5 1.5 0 0 1 21 9v9a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18Z" />,
  search: <><circle cx="10.5" cy="10.5" r="6.5" /><path d="m20 20-4.6-4.6" /></>,
  calendar: <><rect x="3" y="5" width="18" height="16" rx="2" /><path d="M3 10h18M8 3v4M16 3v4" /></>,
  chat: <path d="M4 5h16v11H9l-5 4z" />,
  expand: <path d="M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7" />,
  up: <path d="m6 15 6-6 6 6" />,
  down: <path d="m6 9 6 6 6-6" />,
  left: <path d="m15 4-8 8 8 8" />,
  right: <path d="m9 4 8 8-8 8" />,
  arrow: <path d="M4 12h15m-6-6 6 6-6 6" />,
  save: <path d="M12 3v12m-5-5 5 5 5-5M5 16v4h14v-4" />,
  grid: <><rect x="3" y="3" width="7" height="7" rx="1" /><rect x="14" y="3" width="7" height="7" rx="1" /><rect x="3" y="14" width="7" height="7" rx="1" /><rect x="14" y="14" width="7" height="7" rx="1" /></>,
  user: <><circle cx="12" cy="8" r="3.5" /><path d="M4.5 20v-2a7.5 7.5 0 0 1 15 0v2" /></>,
  lock: <><rect x="5" y="10" width="14" height="11" rx="2" /><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 4v3" /></>,
  logout: <path d="M10 4H5v16h5M14 8l4 4-4 4M9 12h9" />,
  trash: <path d="M9 4.5h6M4.5 7.5h15M6 7.5 7 20h10l1-12.5M10 11v6M14 11v6" />,
};

export default function Icon({ name, size = 18 }) {
  return (
    <svg className="icon" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{PATHS[name]}</svg>
  );
}

export function FolderArt({ width = 100 }) {
  return (
    <svg width={width} viewBox="0 0 120 92" aria-hidden="true">
      <path d="M9 18Q9 10 17 10H45L55 21H102Q111 21 111 30V76Q111 84 103 84H17Q9 84 9 76Z" fill="#c591a5" />
      <path d="M9 31Q9 24 18 24H102Q111 24 111 32V76Q111 84 103 84H17Q9 84 9 76Z" fill="#e8b4c8" />
      <path d="M13 31H107" stroke="#f5dee7" strokeWidth="2" />
    </svg>
  );
}
