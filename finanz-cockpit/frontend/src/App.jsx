import { useCallback, useEffect, useState } from "react";
import {
  Bot, FileUp, LayoutDashboard, LogOut, Moon, PiggyBank, Receipt, Settings as SettingsIcon, ShieldCheck,
  Sun, Table2, TrendingUp, Wallet, WifiOff, Lock,
} from "lucide-react";
import { api, setUnauthorisedHandler } from "./api.js";
import Login from "./pages/Login.jsx";
import Overview from "./pages/Overview.jsx";
import Documents from "./pages/Documents.jsx";
import DataEntry from "./pages/DataEntry.jsx";
import Cashflow from "./pages/Cashflow.jsx";
import Taxes from "./pages/Taxes.jsx";
import Portfolio from "./pages/Portfolio.jsx";
import Planning from "./pages/Planning.jsx";
import Insurance from "./pages/Insurance.jsx";
import Advisor from "./pages/Advisor.jsx";
import Settings from "./pages/Settings.jsx";

const PAGES = [
  ["overview", "Overview", LayoutDashboard, Overview],
  ["documents", "Upload", FileUp, Documents],
  ["cashflow", "Cash flow", Wallet, Cashflow],
  ["taxes", "Taxes", Receipt, Taxes],
  ["portfolio", "Portfolio", TrendingUp, Portfolio],
  ["planning", "Retirement & kids", PiggyBank, Planning],
  ["insurance", "Insurance", ShieldCheck, Insurance],
  ["advisor", "Advisor", Bot, Advisor],
  ["data", "My data", Table2, DataEntry],
  ["settings", "Settings", SettingsIcon, Settings],
];

const initialTheme = () =>
  localStorage.getItem("theme") || (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");

export default function App() {
  const [me, setMe] = useState(undefined);
  const [page, setPage] = useState(() => window.location.hash.slice(1) || "overview");
  const [theme, setTheme] = useState(initialTheme);
  const [status, setStatus] = useState(null);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("theme", theme);
  }, [theme]);

  const loadMe = useCallback(() => api.get("/me").then(setMe).catch(() => setMe(null)), []);

  useEffect(() => {
    setUnauthorisedHandler(() => setMe(null));
    loadMe();
    api.get("/status").then(setStatus).catch(() => {});
    const onHash = () => setPage(window.location.hash.slice(1) || "overview");
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [loadMe]);

  const go = (id) => { window.location.hash = id; };

  if (me === undefined) return null;
  if (!me) return <Login onDone={loadMe} />;

  const Current = (PAGES.find(([id]) => id === page) || PAGES[0])[3];
  const logout = async () => { await api.post("/logout"); setMe(null); go("overview"); };

  return (
    <div className="shell">
      <nav className="sidebar">
        <div className="brand"><div className="logo"><TrendingUp size={18} /></div><span>Finanz Cockpit</span></div>
        {PAGES.map(([id, label, Icon]) => (
          <button key={id} className={`nav ${page === id ? "active" : ""}`} onClick={() => go(id)}>
            <Icon size={18} /><span>{label}</span>
          </button>
        ))}
        <div className="spacer" />
        <div className="privacy" title="All data is stored and processed on this computer">
          {status?.offline ? <WifiOff size={15} /> : <Lock size={15} />}
          <span>{status?.offline ? "Offline mode" : "Data stays local"}</span>
        </div>
        <div className="profile">
          <div className="avatar">{me.name.slice(0, 1).toUpperCase()}</div>
          <span className="grow">{me.name}</span>
          <button className="icon" onClick={() => setTheme(theme === "dark" ? "light" : "dark")} aria-label="Toggle theme">
            {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
          </button>
          <button className="icon" onClick={logout} aria-label="Sign out"><LogOut size={16} /></button>
        </div>
      </nav>
      <main key={me.id}><Current me={me} reloadMe={loadMe} go={go} /></main>
    </div>
  );
}
