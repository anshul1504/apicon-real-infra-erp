/** Credit line shared by the app shell and the auth pages. */
export function Credit() {
  return (
    <span className="credit">
      Design &amp; Developed by <a href="https://thewebfix.in" target="_blank" rel="noreferrer">The Webfix</a>
    </span>
  );
}

export default function Footer() {
  return (
    <footer className="app-foot">
      <span>© {new Date().getFullYear()} Apicon Real Infra · BridgeLink ERP</span>
      <Credit />
    </footer>
  );
}
