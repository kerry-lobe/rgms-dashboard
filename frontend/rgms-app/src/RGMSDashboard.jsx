import React, { useState, useEffect, useCallback } from "react";

/*
  RGMS Dashboard — Rural Solar-Grid Management System
  Palette: warm white / leaf green / turmeric yellow / rust-orange (alerts)
  This version polls the real backend (dashboard-api) every 4s instead of
  generating mock data. Set VITE_API_BASE in .env if not proxying through /api.
*/

const LIGHT_PALETTE = {
  paper: "#F7F9EE", paperDim: "#EDF2E4", ink: "#22332A", inkSoft: "#5B6D5E",
  leaf700: "#71886A", leaf600: "#88A47F", leaf500: "#A7BA99", leaf100: "#E9F0E0", leafBorder: "#C6D1B7",
  sun500: "#D5A219", sun600: "#B88518", sun100: "#FFF4C9", sunBorder: "#E0C26C",
  clay600: "#2B4F81", clay100: "#D9E1F0", line: "#D7D9CC",
};

const DARK_PALETTE = {
  paper: "#0C1912", paperDim: "#13261A", ink: "#E6EDE4", inkSoft: "#9FB8A4",
  leaf700: "#9BCB8E", leaf600: "#85A776", leaf500: "#7AA67E", leaf100: "#233E31", leafBorder: "#426349",
  sun500: "#E5C75E", sun600: "#C9A43F", sun100: "#3C3117", sunBorder: "#6A5B2F",
  clay600: "#4C70A9", clay100: "#223D59", line: "#2E453C",
};

const API_BASE = import.meta.env.VITE_API_BASE || "/api";

function getPalette(theme) {
  return theme === "dark" ? { ...LIGHT_PALETTE, ...DARK_PALETTE } : LIGHT_PALETTE;
}

function StatusDot({ color }) {
  return <span style={{ display: "inline-block", width: 8, height: 8, borderRadius: 99, background: color, marginRight: 6 }} />;
}

function Card({ children, accent, style, palette = LIGHT_PALETTE }) {
  return (
    <div style={{ background: palette.paper, border: `1px solid ${accent || palette.line}`, borderRadius: 20, padding: "22px 24px", boxShadow: `0 20px 55px rgba(22, 38, 22, 0.07)`, ...style }}>
      {children}
    </div>
  );
}

function ZoneRow({ zoneId, zone, maxLoad, onToggle, palette = LIGHT_PALETTE }) {
  const tierColor = { 1: palette.leaf700, 2: palette.leaf500, 3: palette.sun600, 4: palette.clay600 }[zone.priority] || palette.leaf500;
  const widthPct = Math.max(6, (zone.load_kw / maxLoad) * 100);
  return (
    <div style={{ display: "flex", alignItems: "center", padding: "10px 0", borderBottom: `1px solid ${palette.line}` }}>
      <div style={{ width: 168, fontSize: 13.5, color: palette.ink, fontWeight: 600 }}>{zone.name}</div>
      <div style={{ flex: 1, margin: "0 14px" }}>
        <div style={{ height: 16, background: palette.paperDim, borderRadius: 5, overflow: "hidden" }}>
          <div style={{ height: "100%", width: `${widthPct}%`, background: zone.active ? tierColor : palette.line, opacity: zone.active ? 1 : 0.5, transition: "width 0.4s ease" }} />
        </div>
      </div>
      <div style={{ width: 56, textAlign: "right", fontSize: 12.5, fontFamily: "'IBM Plex Mono', monospace", color: palette.inkSoft }}>{zone.load_kw.toFixed(1)}kW</div>
      <button
        onClick={() => onToggle(zoneId, !zone.active)}
        style={{ width: 84, textAlign: "right", fontSize: 11.5, fontWeight: 600, background: "none", border: "none", cursor: "pointer" }}
      >
        <span style={{ color: zone.active ? palette.leaf700 : palette.clay600 }}>{zone.active ? "SERVED" : "SHED"}</span>
      </button>
    </div>
  );
}

function formatMoney(value) {
  const amount = Number(value || 0);
  return new Intl.NumberFormat('fr-FR', { style: 'currency', currency: 'XAF', maximumFractionDigits: 0 }).format(amount).replace(/XAF/, 'FCFA');
}

function summaryCard(title, value, description, palette) {
  return (
    <Card key={title} palette={palette} style={{ minWidth: 220 }}>
      <div style={{ fontSize: 11.5, textTransform: 'uppercase', letterSpacing: '0.08em', color: palette.inkSoft, marginBottom: 10 }}>{title}</div>
      <div style={{ fontSize: 30, fontWeight: 700, color: palette.ink }}>{value}</div>
      {description ? <div style={{ fontSize: 12.5, color: palette.inkSoft, marginTop: 8 }}>{description}</div> : null}
    </Card>
  );
}

const SIDEBAR_SECTIONS = [
  { id: "dashboard", label: "Overview" },
  { id: "customers", label: "Customers" },
  { id: "billing", label: "Billing" },
  { id: "payments", label: "Payments" },
  { id: "reports", label: "Reports" },
  { id: "faults", label: "Faults" },
];

export default function RGMSDashboard() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [theme, setTheme] = useState(() => {
    if (typeof window === "undefined") return "light";
    return window.localStorage.getItem("rgms-theme") === "dark" ? "dark" : "light";
  });
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [activeSection, setActiveSection] = useState("dashboard");
  const [customers, setCustomers] = useState([]);
  const [bills, setBills] = useState([]);
  const [payments, setPayments] = useState([]);
  const [faults, setFaults] = useState([]);
  const [reports, setReports] = useState({});
  const [meterReadings, setMeterReadings] = useState([]);
  const [customerForm, setCustomerForm] = useState({ name: "", address: "", meter_number: "", phone: "" });
  const [billForm, setBillForm] = useState({ customer_id: "", consumption_kwh: "", description: "" });
  const [paymentForm, setPaymentForm] = useState({ bill_id: "", amount: "", method: "cash" });
  const [readingForm, setReadingForm] = useState({ customer_id: "", reading_kwh: "" });
  const [faultForm, setFaultForm] = useState({ customer_id: "", description: "", severity: "medium" });
  const [customerSearch, setCustomerSearch] = useState("");
  const palette = getPalette(theme);
  const filteredCustomers = customers.filter((customer) => {
    const query = customerSearch.trim().toLowerCase();
    if (!query) return true;
    return [customer.name, customer.address, customer.meter_number, customer.phone]
      .filter(Boolean)
      .some((value) => value.toLowerCase().includes(query));
  });

  const apiFetch = useCallback(async (path, options = {}) => {
    const res = await fetch(`${API_BASE}${path}`, options);
    if (!res.ok) {
      throw new Error(`HTTP ${res.status} ${res.statusText}`);
    }
    return res.json();
  }, []);

  const fetchDashboard = useCallback(async () => {
    try {
      const json = await apiFetch("/dashboard");
      setData(json);
      setError(null);
    } catch (e) {
      setError(e.message);
    }
  }, [apiFetch]);

  const toggleZone = useCallback(async (zoneId, active) => {
    try {
      await apiFetch(`/grid/zones/${zoneId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ active }),
      });
      fetchDashboard();
    } catch (e) {
      console.error("Failed to toggle zone", e);
    }
  }, [apiFetch, fetchDashboard]);

  const refreshAdminData = useCallback(async () => {
    try {
      const [customersRes, billsRes, paymentsRes, faultsRes, reportsRes] = await Promise.all([
        apiFetch("/customers"),
        apiFetch("/bills"),
        apiFetch("/payments"),
        apiFetch("/faults"),
        apiFetch("/reports/overview"),
      ]);
      setCustomers(customersRes);
      setBills(billsRes);
      setPayments(paymentsRes);
      setFaults(faultsRes);
      setReports(reportsRes);
    } catch (e) {
      console.error("Admin refresh failed", e);
    }
  }, [apiFetch]);

  const createCustomer = async () => {
    try {
      await apiFetch("/customers", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(customerForm),
      });
      setCustomerForm({ name: "", address: "", meter_number: "", phone: "" });
      await refreshAdminData();
    } catch (e) {
      console.error("Create customer failed", e);
    }
  };

  const updateCustomer = async (customerId, updates) => {
    try {
      await apiFetch(`/customers/${customerId}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(updates),
      });
      await refreshAdminData();
    } catch (e) {
      console.error("Update customer failed", e);
    }
  };

  const deleteCustomer = async (customerId) => {
    try {
      await apiFetch(`/customers/${customerId}`, { method: "DELETE" });
      await refreshAdminData();
    } catch (e) {
      console.error("Delete customer failed", e);
    }
  };

  const createBill = async () => {
    try {
      await apiFetch("/bills", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          customer_id: Number(billForm.customer_id),
          consumption_kwh: Number(billForm.consumption_kwh),
          description: billForm.description,
        }),
      });
      setBillForm({ customer_id: "", consumption_kwh: "", description: "" });
      await refreshAdminData();
    } catch (e) {
      console.error("Create bill failed", e);
    }
  };

  const createPayment = async () => {
    try {
      await apiFetch("/payments", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          bill_id: Number(paymentForm.bill_id),
          amount: Number(paymentForm.amount),
          method: paymentForm.method,
        }),
      });
      setPaymentForm({ bill_id: "", amount: "", method: "cash" });
      await refreshAdminData();
    } catch (e) {
      console.error("Create payment failed", e);
    }
  };

  const addMeterReading = async () => {
    try {
      await apiFetch("/meter-readings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          customer_id: Number(readingForm.customer_id),
          reading_kwh: Number(readingForm.reading_kwh),
        }),
      });
      setReadingForm({ customer_id: "", reading_kwh: "" });
      await refreshAdminData();
    } catch (e) {
      console.error("Add meter reading failed", e);
    }
  };

  const recordFault = async () => {
    try {
      await apiFetch("/faults", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          customer_id: Number(faultForm.customer_id),
          description: faultForm.description,
          severity: faultForm.severity,
        }),
      });
      setFaultForm({ customer_id: "", description: "", severity: "medium" });
      await refreshAdminData();
    } catch (e) {
      console.error("Record fault failed", e);
    }
  };

  useEffect(() => {
    fetchDashboard();
    refreshAdminData();
    const id = setInterval(fetchDashboard, 4000);
    return () => clearInterval(id);
  }, [fetchDashboard, refreshAdminData]);

  useEffect(() => {
    if (typeof window !== "undefined") {
      window.localStorage.setItem("rgms-theme", theme);
      document.documentElement.setAttribute("data-theme", theme);
    }
  }, [theme]);

  const wrapperStyle = { fontFamily: "'IBM Plex Sans', -apple-system, sans-serif", background: theme === "dark" ? "#07130d" : "#F5FBF2", minHeight: "100vh", width: "100%", color: palette.ink };

  if (error && !data) {
    return (
      <div style={{ ...wrapperStyle, display: "flex", alignItems: "center", justifyContent: "center" }}>
        <Card accent={palette.clay100} style={{ background: palette.clay100, maxWidth: 420 }} palette={palette}>
          <div style={{ fontWeight: 600, color: palette.clay600, marginBottom: 6 }}>Can't reach the dashboard API</div>
          <div style={{ fontSize: 13, color: palette.inkSoft }}>
            Checked {API_BASE}/dashboard and got: {error}. Confirm the dashboard-api service is running and reachable
            (e.g. <code>kubectl port-forward svc/dashboard-api 8080:80</code> and set VITE_API_BASE accordingly).
          </div>
        </Card>
      </div>
    );
  }

  if (!data) {
    return (
      <div style={{ ...wrapperStyle, display: "flex", alignItems: "center", justifyContent: "center" }}>
        <div style={{ color: palette.inkSoft }}>Loading grid data…</div>
      </div>
    );
  }

  const { solar, weather, grid, alerts } = data;
  const zonesObj = grid?.zones || {};
  // grid summary endpoint doesn't include full zone objects; dashboard aggregator
  // should be extended to include them, or fetch /grid/zones separately if needed.
  const battery = solar?.battery || { chargePercent: 0, status: "unknown", chargeAh: 0 };
  const battColor = battery.status === "critical" ? palette.clay600 : battery.status === "low" ? palette.sun600 : palette.leaf700;
  const activeZoneCount = grid?.active_zones?.length || 0;
  const shedZoneCount = grid?.shed_zones?.length || 0;

  return (
    <div style={wrapperStyle}>
      <link rel="preconnect" href="https://fonts.googleapis.com" />
      <link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&family=Fraunces:opsz,wght@9..144,500;9..144,600&display=swap" rel="stylesheet" />
      <style>{`.rgms-title { font-family: 'Fraunces', serif; } button:focus-visible { outline: 2px solid ${palette.leaf500}; outline-offset: 2px; }`}</style>

      <div style={{ display: "flex", minHeight: "100vh", width: "100%", maxWidth: "100%", boxSizing: "border-box", overflowX: "hidden" }}>
        <aside style={{ width: sidebarOpen ? 280 : 72, minHeight: "100vh", background: theme === "dark" ? "#0E1F17" : "#F5F8EE", borderRight: `1px solid ${palette.line}`, boxSizing: "border-box", padding: "24px 18px", transition: "width 0.25s ease, background 0.25s ease" }}>
          <button
            onClick={() => setSidebarOpen((prev) => !prev)}
            style={{ width: "100%", display: "flex", alignItems: "center", justifyContent: sidebarOpen ? "space-between" : "center", background: palette.paper, border: `1px solid ${palette.line}`, color: palette.ink, borderRadius: 16, padding: "12px 14px", cursor: "pointer", fontWeight: 700, marginBottom: 28 }}
          >
            <span>{sidebarOpen ? "Navigation" : "NAV"}</span>
            <span style={{ color: palette.leaf700 }}>{sidebarOpen ? "〈" : "〉"}</span>
          </button>

          {sidebarOpen && (
            <div style={{ marginBottom: 26 }}>
              <div style={{ fontSize: 14, letterSpacing: "0.08em", textTransform: "uppercase", color: palette.leaf700, fontWeight: 700, marginBottom: 10 }}>Sage Grid</div>
              <div style={{ fontSize: 24, fontWeight: 700, lineHeight: 1.1, color: palette.ink }}>Control your solar + load network</div>
            </div>
          )}

          <nav style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {SIDEBAR_SECTIONS.map((section) => (
              <button
                key={section.id}
                onClick={() => setActiveSection(section.id)}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: sidebarOpen ? "space-between" : "center",
                  width: "100%",
                  border: "none",
                  background: activeSection === section.id ? palette.paperDim : "transparent",
                  color: activeSection === section.id ? palette.ink : palette.inkSoft,
                  fontWeight: activeSection === section.id ? 700 : 600,
                  borderRadius: 16,
                  padding: "12px 14px",
                  cursor: "pointer",
                  textAlign: "left",
                }}
              >
                <span style={{ flex: 1, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{section.label}</span>
                {sidebarOpen ? <span style={{ color: palette.sun600 }}>{activeSection === section.id ? "•" : ""}</span> : null}
              </button>
            ))}
          </nav>

          {sidebarOpen && (
            <div style={{ marginTop: 20 }}>
              <label style={{ display: "block", fontSize: 12, fontWeight: 700, color: palette.inkSoft, marginBottom: 8 }}>Search Customers</label>
              <input
                value={customerSearch}
                onChange={(e) => setCustomerSearch(e.target.value)}
                placeholder="Search by name, meter, phone"
                style={{ width: "100%", border: `1px solid ${palette.line}`, borderRadius: 14, padding: "12px 14px", background: palette.paper, color: palette.ink }}
              />
            </div>
          )}

          <div style={{ marginTop: 28, display: "grid", gap: 12 }}>
            <button
              onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
              style={{ border: `1px solid ${palette.line}`, background: palette.paper, color: palette.ink, borderRadius: 16, padding: "12px 14px", cursor: "pointer", fontWeight: 600 }}
            >
              {theme === "dark" ? "Switch to Light" : "Switch to Dark"}
            </button>
            {sidebarOpen && (
              <div style={{ fontSize: 12, color: palette.inkSoft, display: "flex", alignItems: "center", gap: 8 }}>
                <StatusDot color={alerts?.some((a) => a.severity === "critical") ? palette.clay600 : palette.leaf600} />
                {alerts?.some((a) => a.severity === "critical") ? "Attention needed" : "System nominal"}
              </div>
            )}
          </div>
        </aside>

        <main style={{ flex: 1, minHeight: "100vh", padding: "32px 34px 40px", boxSizing: "border-box", background: theme === "dark" ? "#07130d" : "#F7FBF4" }}>
          <div style={{ display: "flex", alignItems: "flex-end", justifyContent: "space-between", flexWrap: "wrap", gap: 16, marginBottom: 26 }}>
            <div>
              <div style={{ fontSize: 12, letterSpacing: "0.08em", color: palette.leaf700, fontWeight: 600, textTransform: "uppercase", marginBottom: 6 }}>Rural Solar-Grid Management System</div>
              <h1 className="rgms-title" style={{ fontSize: 34, margin: 0, fontWeight: 700, color: palette.ink }}>Grid Overview</h1>
            </div>

            <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5, color: palette.inkSoft, fontFamily: "'IBM Plex Mono', monospace" }}>
                <StatusDot color={alerts?.some((a) => a.severity === "critical") ? palette.clay600 : palette.leaf500} />
                {alerts?.some((a) => a.severity === "critical") ? "ATTENTION NEEDED" : "SYSTEM NOMINAL"}
              </div>
            </div>
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))", gap: 22, marginBottom: 22 }}>
            <Card accent={palette.sunBorder} style={{ background: palette.sun100 }} palette={palette}>
              <div style={{ fontSize: 11.5, fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase", color: palette.sun600, marginBottom: 8 }}>Solar Generation</div>
              <div style={{ fontSize: 34, fontWeight: 700, fontFamily: "'IBM Plex Mono', monospace" }}>{((solar?.totalGenerationW || 0) / 1000).toFixed(2)}<span style={{ fontSize: 16, fontWeight: 500, color: palette.inkSoft }}> kW</span></div>
              <div style={{ fontSize: 12, color: palette.inkSoft, marginTop: 4 }}>Irradiance {(solar?.irradianceWm2 || 0).toFixed(0)} W/m²</div>
            </Card>

            <Card accent={battColor === palette.clay600 ? palette.clay100 : palette.leafBorder} style={{ background: battColor === palette.clay600 ? palette.clay100 : palette.leaf100 }} palette={palette}>
              <div style={{ fontSize: 11.5, fontWeight: 600, letterSpacing: "0.06em", textTransform: "uppercase", color: battColor, marginBottom: 8 }}>Battery Reserve</div>
              <div style={{ fontSize: 34, fontWeight: 700, fontFamily: "'IBM Plex Mono', monospace" }}>{battery.chargePercent}<span style={{ fontSize: 16, fontWeight: 500, color: palette.inkSoft }}>%</span></div>
              <div style={{ fontSize: 12, color: palette.inkSoft, marginTop: 4 }}>{battery.chargeAh} Ah · status: {battery.status}</div>
            </Card>
          </div>

          <Card accent={shedZoneCount > 0 ? palette.clay100 : palette.leafBorder} style={{ background: shedZoneCount > 0 ? (theme === "dark" ? "#2B221B" : "#FCF6F1") : palette.leaf100, marginBottom: 18, display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }} palette={palette}>
            <div style={{ display: "flex", gap: 28, flexWrap: "wrap" }}>
              <div><div style={{ fontSize: 11, color: palette.inkSoft, textTransform: "uppercase" }}>Total Load</div><div style={{ fontFamily: "'IBM Plex Mono', monospace", fontSize: 18, fontWeight: 600 }}>{grid?.total_load_kw?.toFixed?.(1) ?? "—"} kW</div></div>
              <div><div style={{ fontSize: 11, color: palette.inkSoft, textTransform: "uppercase" }}>Active Load</div><div style={{ fontFamily: "'IBM Plex Mono', monospace", fontSize: 18, fontWeight: 600, color: palette.leaf700 }}>{grid?.active_load_kw?.toFixed?.(1) ?? "—"} kW</div></div>
              <div><div style={{ fontSize: 11, color: palette.inkSoft, textTransform: "uppercase" }}>Zones Active / Shed</div><div style={{ fontFamily: "'IBM Plex Mono', monospace", fontSize: 18, fontWeight: 600 }}>{activeZoneCount} / {shedZoneCount}</div></div>
            </div>
            <div style={{ fontSize: 13, fontWeight: 600, color: shedZoneCount > 0 ? palette.clay600 : palette.leaf700 }}>
              {shedZoneCount > 0 ? `Load shedding active — ${shedZoneCount} zone(s) shed` : "All zones served"}
            </div>
          </Card>

          <Card style={{ marginBottom: 18 }} palette={palette}>
            <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 4 }}>Zone Load — by priority tier</div>
            <div style={{ fontSize: 11.5, color: palette.inkSoft, marginBottom: 14 }}>Bar length is each zone's share of the largest single zone's demand. Click SERVED/SHED to override.</div>
            {Object.keys(zonesObj).length > 0 && (() => {
              const maxLoad = Math.max(...Object.values(zonesObj).map((z) => z.load_kw));
              return Object.entries(zonesObj)
                .sort((a, b) => a[1].priority - b[1].priority)
                .map(([id, z]) => <ZoneRow key={id} zoneId={id} zone={z} maxLoad={maxLoad} onToggle={toggleZone} palette={palette} />);
            })()}
          </Card>

          <Card style={{ marginBottom: 18 }} palette={palette}>
            <div style={{ fontSize: 13, fontWeight: 600, marginBottom: 12 }}>Active Alerts</div>
            {(!alerts || alerts.length === 0) ? (
              <div style={{ fontSize: 12.5, color: palette.inkSoft }}>No active alerts.</div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {alerts.map((a, i) => {
                  const color = a.severity === "critical" ? palette.clay600 : a.severity === "warning" ? palette.sun600 : palette.leaf600;
                  return (
                    <div key={i} style={{ display: "flex", alignItems: "flex-start", fontSize: 12.5, gap: 8 }}>
                      <span style={{ marginTop: 4 }}><StatusDot color={color} /></span>
                      <div><div style={{ fontWeight: 600, color }}>{a.severity?.toUpperCase()}</div><div>{a.message}</div></div>
                    </div>
                  );
                })}
              </div>
            )}
          </Card>

          <div style={{ marginTop: 24, fontSize: 11, color: palette.inkSoft, textAlign: "center" }}>
            Live data from solar-simulator, weather-simulator, grid-controller and alert-service · refreshes every 4s
          </div>

          <Card style={{ marginTop: 32, padding: 0, overflow: "hidden" }} palette={palette}>
            <div style={{ display: "flex", borderBottom: `1px solid ${palette.line}`, background: palette.paper }}>
              {SIDEBAR_SECTIONS.map((section) => (
                <button
                  key={section.id}
                  onClick={() => setActiveSection(section.id)}
                  style={{
                    flex: 1,
                    padding: "12px 16px",
                    cursor: "pointer",
                    border: "none",
                    background: activeSection === section.id ? palette.paperDim : palette.paper,
                    color: palette.ink,
                    fontWeight: activeSection === section.id ? 700 : 500,
                    borderBottom: activeSection === section.id ? `3px solid ${palette.leaf700}` : "3px solid transparent",
                  }}
                >
                  {section.label}
                </button>
              ))}
            </div>
            <div style={{ padding: 20 }}>
              {activeSection === "dashboard" && (
              <div>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 20, marginBottom: 22 }}>
                  {summaryCard("Total customers", customers.length, "Customers registered in the system", palette)}
                  {summaryCard("Bills generated", bills.length, "All generated bills", palette)}
                  {summaryCard("Payments recorded", payments.length, "Payment transactions logged", palette)}
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: 16 }}>
                  {summaryCard("Outstanding due", formatMoney(reports.outstanding_bills), "Amount still owed", palette)}
                  {summaryCard("Revenue", formatMoney(reports.total_revenue), "Collected from payments", palette)}
                  {summaryCard("Paid bills", reports.bills_paid, "Bills marked paid", palette)}
                </div>
              </div>
            )}

            {activeSection === "customers" && (
              <div>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 16, marginBottom: 20 }}>
                  <Card palette={palette}>
                    <div style={{ fontSize: 14, fontWeight: 700, marginBottom: 12 }}>Register Customer</div>
                    {[
                      { label: "Name", value: customerForm.name, key: "name" },
                      { label: "Address", value: customerForm.address, key: "address" },
                      { label: "Meter number", value: customerForm.meter_number, key: "meter_number" },
                      { label: "Phone", value: customerForm.phone, key: "phone" },
                    ].map((field) => (
                      <label key={field.key} style={{ display: "block", marginBottom: 10, fontSize: 13, color: palette.inkSoft }}>
                        <div style={{ marginBottom: 6 }}>{field.label}</div>
                        <input
                          value={field.value}
                          onChange={(e) => setCustomerForm((prev) => ({ ...prev, [field.key]: e.target.value }))}
                          style={{ width: "100%", border: `1px solid ${palette.line}`, borderRadius: 8, padding: "10px 12px", background: palette.paper, color: palette.ink }}
                        />
                      </label>
                    ))}
                    <button onClick={createCustomer} style={{ marginTop: 12, padding: "10px 16px", border: "none", borderRadius: 8, background: palette.leaf700, color: "white", cursor: "pointer" }}>Create customer</button>
                  </Card>

                  <Card palette={palette}>
                    <div style={{ fontSize: 14, fontWeight: 700, marginBottom: 12 }}>Customer List</div>
                    {filteredCustomers.length === 0 ? (
                      <div style={{ color: palette.inkSoft }}>{customerSearch ? "No matching customers found." : "No customers yet."}</div>
                    ) : (
                      <div style={{ display: "grid", gap: 10 }}>
                        {filteredCustomers.map((customer) => (
                          <div key={customer.id} style={{ padding: 12, border: `1px solid ${palette.line}`, borderRadius: 10, background: palette.paperDim }}>
                            <div style={{ fontWeight: 700, marginBottom: 4 }}>{customer.name}</div>
                            <div style={{ fontSize: 12, color: palette.inkSoft }}>{customer.address}</div>
                            <div style={{ fontSize: 12, color: palette.inkSoft, marginTop: 6 }}>Meter: {customer.meter_number}</div>
                            <div style={{ fontSize: 12, color: palette.inkSoft }}>Phone: {customer.phone}</div>
                            <button onClick={() => deleteCustomer(customer.id)} style={{ marginTop: 10, padding: "8px 10px", border: "none", borderRadius: 8, background: palette.clay600, color: "white", cursor: "pointer" }}>Delete</button>
                          </div>
                        ))}
                      </div>
                    )}
                  </Card>
                </div>
              </div>
            )}

            {activeSection === "billing" && (
              <div>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 16, marginBottom: 20 }}>
                  <Card palette={palette}>
                    <div style={{ fontSize: 14, fontWeight: 700, marginBottom: 12 }}>Generate Bill</div>
                    <label style={{ display: "block", marginBottom: 10, fontSize: 13, color: palette.inkSoft }}>
                      Customer ID
                      <input value={billForm.customer_id} onChange={(e) => setBillForm((prev) => ({ ...prev, customer_id: e.target.value }))} style={{ width: "100%", border: `1px solid ${palette.line}`, borderRadius: 8, padding: "10px 12px" }} />
                    </label>
                    <label style={{ display: "block", marginBottom: 10, fontSize: 13, color: palette.inkSoft }}>
                      Consumption (kWh)
                      <input value={billForm.consumption_kwh} onChange={(e) => setBillForm((prev) => ({ ...prev, consumption_kwh: e.target.value }))} style={{ width: "100%", border: `1px solid ${palette.line}`, borderRadius: 8, padding: "10px 12px" }} />
                    </label>
                    <label style={{ display: "block", marginBottom: 10, fontSize: 13, color: palette.inkSoft }}>
                      Description
                      <input value={billForm.description} onChange={(e) => setBillForm((prev) => ({ ...prev, description: e.target.value }))} style={{ width: "100%", border: `1px solid ${palette.line}`, borderRadius: 8, padding: "10px 12px" }} />
                    </label>
                    <button onClick={createBill} style={{ marginTop: 12, padding: "10px 16px", border: "none", borderRadius: 8, background: palette.leaf700, color: "white", cursor: "pointer" }}>Create bill</button>
                  </Card>

                  <Card palette={palette}>
                    <div style={{ fontSize: 14, fontWeight: 700, marginBottom: 12 }}>Meter Readings</div>
                    <label style={{ display: "block", marginBottom: 10, fontSize: 13, color: palette.inkSoft }}>
                      Customer ID
                      <input value={readingForm.customer_id} onChange={(e) => setReadingForm((prev) => ({ ...prev, customer_id: e.target.value }))} style={{ width: "100%", border: `1px solid ${palette.line}`, borderRadius: 8, padding: "10px 12px" }} />
                    </label>
                    <label style={{ display: "block", marginBottom: 10, fontSize: 13, color: palette.inkSoft }}>
                      Reading (kWh)
                      <input value={readingForm.reading_kwh} onChange={(e) => setReadingForm((prev) => ({ ...prev, reading_kwh: e.target.value }))} style={{ width: "100%", border: `1px solid ${palette.line}`, borderRadius: 8, padding: "10px 12px" }} />
                    </label>
                    <button onClick={addMeterReading} style={{ marginTop: 12, padding: "10px 16px", border: "none", borderRadius: 8, background: palette.leaf700, color: "white", cursor: "pointer" }}>Record reading</button>
                  </Card>
                </div>
                <Card palette={palette}>
                  <div style={{ fontSize: 14, fontWeight: 700, marginBottom: 12 }}>All Bills</div>
                  {bills.length === 0 ? <div style={{ color: palette.inkSoft }}>No bills generated yet.</div> : (
                    <div style={{ display: "grid", gap: 10 }}>
                      {bills.map((bill) => (
                        <div key={bill.id} style={{ padding: 12, border: `1px solid ${palette.line}`, borderRadius: 10 }}>
                          <div style={{ fontWeight: 700 }}>{bill.description}</div>
                          <div style={{ fontSize: 12, color: palette.inkSoft }}>Customer {bill.customer_id} · {bill.consumption_kwh} kWh</div>
                          <div style={{ fontSize: 12, color: palette.inkSoft }}>Amount: {formatMoney(bill.amount)} · Status: {bill.status}</div>
                        </div>
                      ))}
                    </div>
                  )}
                </Card>
              </div>
            )}

            {activeSection === "payments" && (
              <div>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 16, marginBottom: 20 }}>
                  <Card palette={palette}>
                    <div style={{ fontSize: 14, fontWeight: 700, marginBottom: 12 }}>Record Payment</div>
                    <label style={{ display: "block", marginBottom: 10, fontSize: 13, color: palette.inkSoft }}>
                      Bill ID
                      <input value={paymentForm.bill_id} onChange={(e) => setPaymentForm((prev) => ({ ...prev, bill_id: e.target.value }))} style={{ width: "100%", border: `1px solid ${palette.line}`, borderRadius: 8, padding: "10px 12px" }} />
                    </label>
                    <label style={{ display: "block", marginBottom: 10, fontSize: 13, color: palette.inkSoft }}>
                      Amount
                      <input value={paymentForm.amount} onChange={(e) => setPaymentForm((prev) => ({ ...prev, amount: e.target.value }))} style={{ width: "100%", border: `1px solid ${palette.line}`, borderRadius: 8, padding: "10px 12px" }} />
                    </label>
                    <label style={{ display: "block", marginBottom: 10, fontSize: 13, color: palette.inkSoft }}>
                      Method
                      <select value={paymentForm.method} onChange={(e) => setPaymentForm((prev) => ({ ...prev, method: e.target.value }))} style={{ width: "100%", border: `1px solid ${palette.line}`, borderRadius: 8, padding: "10px 12px", background: palette.paper, color: palette.ink }}>
                        <option value="cash">Cash</option>
                        <option value="card">Card</option>
                        <option value="mobile">Mobile</option>
                      </select>
                    </label>
                    <button onClick={createPayment} style={{ marginTop: 12, padding: "10px 16px", border: "none", borderRadius: 8, background: palette.leaf700, color: "white", cursor: "pointer" }}>Submit payment</button>
                  </Card>

                  <Card palette={palette}>
                    <div style={{ fontSize: 14, fontWeight: 700, marginBottom: 12 }}>Payment History</div>
                    {payments.length === 0 ? <div style={{ color: palette.inkSoft }}>No payments recorded.</div> : (
                      <div style={{ display: "grid", gap: 10 }}>
                        {payments.map((payment) => (
                          <div key={payment.id} style={{ padding: 12, border: `1px solid ${palette.line}`, borderRadius: 10 }}>
                            <div style={{ fontWeight: 700 }}>{formatMoney(payment.amount)}</div>
                            <div style={{ fontSize: 12, color: palette.inkSoft }}>Bill {payment.bill_id} · Customer {payment.customer_id}</div>
                          </div>
                        ))}
                      </div>
                    )}
                  </Card>
                </div>
              </div>
            )}

            {activeSection === "reports" && (
              <div>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(3, minmax(0, 1fr))", gap: 16, marginBottom: 20 }}>
                  {summaryCard("Customers", customers.length, "Total customers", palette)}
                  {summaryCard("Bills", bills.length, "Total generated", palette)}
                  {summaryCard("Revenue", formatMoney(reports.total_revenue), "Collected amount", palette)}
                </div>
                <Card palette={palette}>
                  <div style={{ fontSize: 14, fontWeight: 700, marginBottom: 12 }}>Reports</div>
                  <div style={{ display: "grid", gap: 10 }}>
                    <div style={{ color: palette.inkSoft }}>Outstanding billing: {formatMoney(reports.outstanding_bills)}</div>
                    <div style={{ color: palette.inkSoft }}>Bills paid: {reports.bills_paid}</div>
                    <div style={{ color: palette.inkSoft }}>Total customers: {reports.total_customers}</div>
                  </div>
                </Card>
              </div>
            )}

            {activeSection === "faults" && (
              <div>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 16, marginBottom: 20 }}>
                  <Card palette={palette}>
                    <div style={{ fontSize: 14, fontWeight: 700, marginBottom: 12 }}>Record Fault</div>
                    <label style={{ display: "block", marginBottom: 10, fontSize: 13, color: palette.inkSoft }}>
                      Customer ID
                      <input value={faultForm.customer_id} onChange={(e) => setFaultForm((prev) => ({ ...prev, customer_id: e.target.value }))} style={{ width: "100%", border: `1px solid ${palette.line}`, borderRadius: 8, padding: "10px 12px" }} />
                    </label>
                    <label style={{ display: "block", marginBottom: 10, fontSize: 13, color: palette.inkSoft }}>
                      Description
                      <textarea value={faultForm.description} onChange={(e) => setFaultForm((prev) => ({ ...prev, description: e.target.value }))} style={{ width: "100%", minHeight: 96, border: `1px solid ${palette.line}`, borderRadius: 8, padding: "10px 12px", background: palette.paper, color: palette.ink }} />
                    </label>
                    <label style={{ display: "block", marginBottom: 10, fontSize: 13, color: palette.inkSoft }}>
                      Severity
                      <select value={faultForm.severity} onChange={(e) => setFaultForm((prev) => ({ ...prev, severity: e.target.value }))} style={{ width: "100%", border: `1px solid ${palette.line}`, borderRadius: 8, padding: "10px 12px", background: palette.paper, color: palette.ink }}>
                        <option value="low">Low</option>
                        <option value="medium">Medium</option>
                        <option value="high">High</option>
                      </select>
                    </label>
                    <button onClick={recordFault} style={{ marginTop: 12, padding: "10px 16px", border: "none", borderRadius: 8, background: palette.leaf700, color: "white", cursor: "pointer" }}>Record fault</button>
                  </Card>

                  <Card palette={palette}>
                    <div style={{ fontSize: 14, fontWeight: 700, marginBottom: 12 }}>Fault Log</div>
                    {faults.length === 0 ? <div style={{ color: palette.inkSoft }}>No faults recorded.</div> : (
                      <div style={{ display: "grid", gap: 10 }}>
                        {faults.map((fault) => (
                          <div key={fault.id} style={{ padding: 12, border: `1px solid ${palette.line}`, borderRadius: 10 }}>
                            <div style={{ fontWeight: 700 }}>{fault.description}</div>
                            <div style={{ fontSize: 12, color: palette.inkSoft }}>Customer {fault.customer_id} · {fault.severity}</div>
                          </div>
                        ))}
                      </div>
                    )}
                  </Card>
                </div>
              </div>
            )}
          </div>
        </Card>
      </main>
    </div>
  </div>
  );
}