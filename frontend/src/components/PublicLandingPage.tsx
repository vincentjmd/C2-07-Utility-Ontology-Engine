import React from 'react';
import {
  Cpu,
  Zap,
  Layers,
  MapPin,
  ShieldCheck,
  FileCheck2,
  ArrowRight,
  Database,
  Lock,
  Network,
  Users,
  ChevronRight,
  Activity,
  AlertCircle,
} from 'lucide-react';

interface PublicLandingPageProps {
  onNavigateLogin: () => void;
}

export const PublicLandingPage: React.FC<PublicLandingPageProps> = ({ onNavigateLogin }) => {
  return (
    <div className="min-h-screen bg-[#f1f5f7] text-[#172630] flex flex-col font-sans selection:bg-brand-600 selection:text-white">
      {/* Top Banner: Synthetic Demonstration Environment Disclosure */}
      <div className="bg-amber-50 border-b border-amber-200 px-4 py-2 text-xs text-amber-900 text-center flex items-center justify-center gap-2">
        <AlertCircle className="w-4 h-4 text-amber-600 shrink-0" />
        <span>
          <strong>Demonstration Environment</strong> — Uses synthetic utility assets, consumer accounts, operational
          records and geographical asset coordinates. No live APEPDCL operational telemetry is accessed.
        </span>
      </div>

      {/* Public Header Bar */}
      <header className="sticky top-0 z-50 bg-white/95 backdrop-blur-md border-b border-[#d7e1e7] px-6 py-4 flex items-center justify-between shadow-xs">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-gradient-to-tr from-brand-600 to-accent-500 flex items-center justify-center shadow-sm">
            <Cpu className="w-5 h-5 text-white" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="font-bold text-lg tracking-tight text-[#172630]">Utility Ontology Engine</span>
              <span className="bg-brand-50 text-brand-700 border border-brand-200 px-2.5 py-0.5 rounded-full text-[11px] font-mono font-semibold">
                Enterprise Platform
              </span>
            </div>
            <p className="text-xs text-[#60717d]">Power Distribution Network Semantic Platform</p>
          </div>
        </div>

        {/* Navigation Links */}
        <nav className="hidden lg:flex items-center gap-8 text-sm font-medium text-[#60717d]">
          <a href="#overview" className="hover:text-brand-700 transition-colors">
            Overview
          </a>
          <a href="#capabilities" className="hover:text-brand-700 transition-colors">
            Platform Capabilities
          </a>
          <a href="#architecture" className="hover:text-brand-700 transition-colors">
            Architecture
          </a>
          <a href="#security" className="hover:text-brand-700 transition-colors">
            Security & Governance
          </a>
          <a href="#about" className="hover:text-brand-700 transition-colors">
            About
          </a>
        </nav>

        {/* Sign In CTA */}
        <div className="flex items-center gap-4">
          <button
            onClick={onNavigateLogin}
            className="flex items-center gap-2 bg-brand-600 hover:bg-brand-700 text-white font-semibold text-sm px-4 py-2 rounded-xl transition-all shadow-sm"
          >
            <span>Sign In</span>
            <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      </header>

      {/* Hero Section */}
      <section id="overview" className="relative py-20 px-6 border-b border-[#d7e1e7] bg-gradient-to-b from-white to-[#f1f5f7]">
        <div className="max-w-6xl mx-auto">
          <div className="text-center max-w-3xl mx-auto mb-12">
            <div className="inline-flex items-center gap-2 bg-brand-50 border border-brand-200 px-3.5 py-1 rounded-full text-xs font-semibold text-brand-700 mb-6">
              <Zap className="w-3.5 h-3.5" />
              <span>Power Distribution Network Semantic Intelligence</span>
            </div>
            <h1 className="text-4xl sm:text-5xl lg:text-6xl font-extrabold text-[#172630] tracking-tight leading-tight mb-6">
              Unified Intelligence for Electrical Distribution Networks
            </h1>
            <p className="text-lg text-[#60717d] leading-relaxed mb-8">
              Connect utility network topology, customer information and operational records through a secure,
              ontology-driven intelligence platform. Ground operational decisions in database facts with deterministic
              governance.
            </p>
            <div className="flex flex-wrap items-center justify-center gap-4">
              <button
                onClick={onNavigateLogin}
                className="flex items-center gap-2.5 bg-gradient-to-r from-brand-600 to-accent-600 hover:from-brand-700 hover:to-brand-600 text-white font-semibold text-base px-6 py-3.5 rounded-xl shadow-md transition-all"
              >
                <span>Access Demonstration Portal</span>
                <ChevronRight className="w-5 h-5" />
              </button>
              <a
                href="#architecture"
                className="flex items-center gap-2 bg-white hover:bg-slate-50 text-[#172630] font-semibold text-base px-6 py-3.5 rounded-xl border border-[#d7e1e7] shadow-xs transition-all"
              >
                <span>Explore Technical Architecture</span>
              </a>
            </div>
          </div>

          {/* Key Grid Metrics Ribbon */}
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4 bg-white border border-slate-200 p-5 rounded-2xl shadow-sm">
            <div className="p-3 text-center border-r border-slate-100 last:border-0">
              <div className="text-2xl font-bold text-slate-900 tabular-nums">4</div>
              <div className="text-xs text-slate-500 mt-1">33/11 kV Substations</div>
            </div>
            <div className="p-3 text-center border-r border-slate-100 last:border-0">
              <div className="text-2xl font-bold text-slate-900 tabular-nums">20</div>
              <div className="text-xs text-slate-500 mt-1">11 kV Primary Feeders</div>
            </div>
            <div className="p-3 text-center border-r border-slate-100 last:border-0">
              <div className="text-2xl font-bold text-slate-900 tabular-nums">300</div>
              <div className="text-xs text-slate-500 mt-1">Distribution Transformers</div>
            </div>
            <div className="p-3 text-center border-r border-slate-100 last:border-0">
              <div className="text-2xl font-bold text-slate-900 tabular-nums">13,501</div>
              <div className="text-xs text-slate-500 mt-1">LT Routing & Tap Poles</div>
            </div>
            <div className="p-3 text-center border-r border-slate-100 last:border-0">
              <div className="text-2xl font-bold text-slate-900 tabular-nums">12,001</div>
              <div className="text-xs text-slate-500 mt-1">Consumers (12k Served)</div>
            </div>
            <div className="p-3 text-center">
              <div className="text-2xl font-bold text-emerald-600 tabular-nums">5</div>
              <div className="text-xs text-slate-500 mt-1">Logical DB Schemas</div>
            </div>
          </div>

          {/* Electrical Distribution Hierarchy Preview */}
          <div className="mt-10 bg-white border border-slate-200 rounded-2xl p-6 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-4 mb-6">
              <div className="flex items-center gap-2">
                <Network className="w-5 h-5 text-brand-600" />
                <h3 className="font-bold text-[#172630] text-sm tracking-wide uppercase">
                  Six-Level Electrical Distribution Hierarchy
                </h3>
              </div>
              <span className="text-xs font-mono text-brand-700 bg-brand-50 px-3 py-1 rounded-full border border-brand-200">
                Deterministic Upstream Graph
              </span>
            </div>

            <div className="grid grid-cols-2 md:grid-cols-6 gap-3 text-center">
              <div className="bg-slate-50 border border-slate-200 p-3.5 rounded-xl">
                <span className="text-[10px] font-mono text-violet-700 font-bold">LEVEL 1</span>
                <div className="text-xs font-semibold text-slate-900 mt-1">Grid Substation</div>
                <div className="text-[11px] text-slate-500 mt-0.5">33/11 kV (4 Units)</div>
              </div>
              <div className="bg-slate-50 border border-slate-200 p-3.5 rounded-xl">
                <span className="text-[10px] font-mono text-indigo-700 font-bold">LEVEL 2</span>
                <div className="text-xs font-semibold text-slate-900 mt-1">Primary Feeder</div>
                <div className="text-[11px] text-slate-500 mt-0.5">11 kV (20 Feeders)</div>
              </div>
              <div className="bg-slate-50 border border-slate-200 p-3.5 rounded-xl">
                <span className="text-[10px] font-mono text-sky-700 font-bold">LEVEL 3</span>
                <div className="text-xs font-semibold text-slate-900 mt-1">Distribution Xfmr</div>
                <div className="text-[11px] text-slate-500 mt-0.5">11 kV/415 V (300 DTR)</div>
              </div>
              <div className="bg-slate-50 border border-slate-200 p-3.5 rounded-xl">
                <span className="text-[10px] font-mono text-teal-700 font-bold">LEVEL 4</span>
                <div className="text-xs font-semibold text-slate-900 mt-1">LT Line Poles</div>
                <div className="text-[11px] text-slate-500 mt-0.5">415 V (13,501 Poles)</div>
              </div>
              <div className="bg-slate-50 border border-slate-200 p-3.5 rounded-xl">
                <span className="text-[10px] font-mono text-emerald-700 font-bold">LEVEL 5</span>
                <div className="text-xs font-semibold text-slate-900 mt-1">Service Tap Drops</div>
                <div className="text-[11px] text-slate-500 mt-0.5">240 V (12,001 Drops)</div>
              </div>
              <div className="bg-slate-50 border border-slate-200 p-3.5 rounded-xl">
                <span className="text-[10px] font-mono text-amber-700 font-bold">LEVEL 6</span>
                <div className="text-xs font-semibold text-slate-900 mt-1">Consumer Meter</div>
                <div className="text-[11px] text-slate-500 mt-0.5">Billing & CIS (12k)</div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Platform Capabilities Section */}
      <section id="capabilities" className="py-20 px-6 border-b border-[#d7e1e7] bg-[#f1f5f7]">
        <div className="max-w-6xl mx-auto">
          <div className="text-center max-w-2xl mx-auto mb-14">
            <h2 className="text-xs font-mono uppercase tracking-widest text-brand-600 mb-2 font-bold">Core Engineering</h2>
            <h3 className="text-3xl sm:text-4xl font-bold text-[#172630] tracking-tight">
              Four Pillars of Power Grid Intelligence
            </h3>
            <p className="text-[#60717d] text-sm mt-3">
              Built specifically for mission-critical electrical distribution systems where probabilistic hallucination
              is unacceptable.
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
            <div className="bg-white border border-[#d7e1e7] p-6 rounded-2xl shadow-sm hover:shadow-md transition-all">
              <div className="w-12 h-12 rounded-xl bg-brand-50 border border-brand-200 text-brand-600 flex items-center justify-center mb-5">
                <Layers className="w-6 h-6" />
              </div>
              <h4 className="text-lg font-bold text-[#172630] mb-2">1. Distribution Network Intelligence</h4>
              <p className="text-sm text-[#60717d] leading-relaxed mb-4">
                Six-level deterministic distribution hierarchy modeling step-downs from 33 kV grid substations down to
                individual 240 V consumer meters. Recursive graph traversal traces upstream power continuity in milliseconds.
              </p>
              <ul className="text-xs text-[#60717d] space-y-1.5 font-mono">
                <li className="flex items-center gap-2">
                  <span className="w-1.5 h-1.5 rounded-full bg-brand-600" />
                  Deterministic upstream power continuity tracing
                </li>
                <li className="flex items-center gap-2">
                  <span className="w-1.5 h-1.5 rounded-full bg-brand-600" />
                  Topology discontinuity detection (orphan meters / DTRs)
                </li>
              </ul>
            </div>

            <div className="bg-white border border-slate-200 p-6 rounded-2xl shadow-sm hover:shadow-md transition-all">
              <div className="w-12 h-12 rounded-xl bg-sky-50 border border-sky-100 text-sky-600 flex items-center justify-center mb-5">
                <MapPin className="w-6 h-6" />
              </div>
              <h4 className="text-lg font-bold text-slate-900 mb-2">2. Geospatial Infrastructure Exploration</h4>
              <p className="text-sm text-slate-600 leading-relaxed mb-4">
                Metric UTM Zone 44N projection with OpenStreetMap road centerline alignment across Siripuram, Waltair,
                Madhurawada, MVP Colony, Gajuwaka, and Kurmannapalem.
              </p>
              <ul className="text-xs text-slate-600 space-y-1.5 font-mono">
                <li className="flex items-center gap-2">
                  <span className="w-1.5 h-1.5 rounded-full bg-sky-600" />
                  Level-of-Detail (LOD) map filtering (13.5k poles)
                </li>
                <li className="flex items-center gap-2">
                  <span className="w-1.5 h-1.5 rounded-full bg-sky-600" />
                  Corridor snapping with zero coordinate collisions
                </li>
              </ul>
            </div>

            <div className="bg-white border border-slate-200 p-6 rounded-2xl shadow-sm hover:shadow-md transition-all">
              <div className="w-12 h-12 rounded-xl bg-teal-50 border border-teal-100 text-teal-600 flex items-center justify-center mb-5">
                <Activity className="w-6 h-6" />
              </div>
              <h4 className="text-lg font-bold text-slate-900 mb-2">3. Operational & Outage Intelligence</h4>
              <p className="text-sm text-slate-600 leading-relaxed mb-4">
                Cross-system deterministic reconciliation across OMS and WFM. Flags operational contradictions while never
                synthesizing restoration times when absent from OMS.
              </p>
              <ul className="text-xs text-slate-600 space-y-1.5 font-mono">
                <li className="flex items-center gap-2">
                  <span className="w-1.5 h-1.5 rounded-full bg-teal-600" />
                  IEEE Std 1366 reliability indices (SAIFI, SAIDI, CAIDI)
                </li>
                <li className="flex items-center gap-2">
                  <span className="w-1.5 h-1.5 rounded-full bg-teal-600" />
                  Automated OMS_WFM_STATUS_CONFLICT detection
                </li>
              </ul>
            </div>

            <div className="bg-white border border-slate-200 p-6 rounded-2xl shadow-sm hover:shadow-md transition-all">
              <div className="w-12 h-12 rounded-xl bg-amber-50 border border-amber-100 text-amber-600 flex items-center justify-center mb-5">
                <FileCheck2 className="w-6 h-6" />
              </div>
              <h4 className="text-lg font-bold text-slate-900 mb-2">4. Governance, Security & Provenance</h4>
              <p className="text-sm text-slate-600 leading-relaxed mb-4">
                Tamper-evident, append-only query audit logging enforced at the gateway layer with division-isolated
                fail-closed RBAC and full parent/child execution trace provenance.
              </p>
              <ul className="text-xs text-slate-600 space-y-1.5 font-mono">
                <li className="flex items-center gap-2">
                  <span className="w-1.5 h-1.5 rounded-full bg-amber-600" />
                  INSERT-only audit schema role boundary
                </li>
                <li className="flex items-center gap-2">
                  <span className="w-1.5 h-1.5 rounded-full bg-amber-600" />
                  Complete request UUID provenance inspection
                </li>
              </ul>
            </div>
          </div>
        </div>
      </section>

      {/* Architecture Section */}
      <section id="architecture" className="py-20 px-6 border-b border-slate-200 bg-white">
        <div className="max-w-6xl mx-auto">
          <div className="text-center max-w-2xl mx-auto mb-14">
            <h2 className="text-xs font-mono uppercase tracking-widest text-brand-600 mb-2 font-bold">System Design</h2>
            <h3 className="text-3xl sm:text-4xl font-bold text-[#172630] tracking-tight">
              Enterprise Multi-Schema Architecture
            </h3>
            <p className="text-[#60717d] text-sm mt-3">
              Five logical PostgreSQL schemas coordinated through a deterministic gateway and role-isolated workspaces.
            </p>
          </div>

          <div className="bg-slate-50 border border-[#d7e1e7] rounded-2xl p-8">
            <div className="grid grid-cols-1 lg:grid-cols-5 gap-6 items-center">
              <div className="lg:col-span-2 space-y-3">
                <div className="text-xs font-mono text-[#60717d] uppercase tracking-wider mb-2 flex items-center gap-2 font-bold">
                  <Database className="w-4 h-4 text-brand-600" />
                  <span>5 Logical PostgreSQL Schemas</span>
                </div>
                <div className="bg-white p-3.5 rounded-xl border border-slate-200">
                  <div className="font-mono text-xs font-bold text-violet-700">network_gis</div>
                  <div className="text-xs text-slate-600">Substations, Feeders, Transformers, Poles</div>
                </div>
                <div className="bg-white p-3.5 rounded-xl border border-slate-200">
                  <div className="font-mono text-xs font-bold text-sky-700">cis</div>
                  <div className="text-xs text-slate-600">Consumer Billing Accounts, Service Connections, Complaints</div>
                </div>
                <div className="bg-white p-3.5 rounded-xl border border-slate-200">
                  <div className="font-mono text-xs font-bold text-teal-700">oms</div>
                  <div className="text-xs text-slate-600">Outage Incidents, Fault Records, Restorations</div>
                </div>
                <div className="bg-white p-3.5 rounded-xl border border-slate-200">
                  <div className="font-mono text-xs font-bold text-emerald-700">wfm</div>
                  <div className="text-xs text-slate-600">Field Maintenance Orders, Crew Dispatch Status</div>
                </div>
                <div className="bg-white p-3.5 rounded-xl border border-slate-200">
                  <div className="font-mono text-xs font-bold text-amber-700">audit</div>
                  <div className="text-xs text-slate-600">Query Audit Logs, Tool Execution Traces (Append-Only)</div>
                </div>
              </div>

              <div className="lg:col-span-1 flex flex-col items-center justify-center p-5 bg-white border border-brand-200 rounded-2xl shadow-sm text-center">
                <div className="w-12 h-12 rounded-2xl bg-brand-50 border border-brand-200 flex items-center justify-center text-brand-600 mb-3">
                  <Zap className="w-6 h-6" />
                </div>
                <div className="text-xs font-bold text-[#172630]">Utility Ontology Engine</div>
                <div className="text-[11px] text-brand-600 font-semibold mt-1">Deterministic Gateway</div>
                <div className="text-[10px] text-[#60717d] mt-2 font-mono">
                  HMAC JWT · Policy Engine · Least Privilege SQL
                </div>
              </div>

              <div className="lg:col-span-2 space-y-3">
                <div className="text-xs font-mono text-[#60717d] uppercase tracking-wider mb-2 flex items-center gap-2 font-bold">
                  <Users className="w-4 h-4 text-brand-600" />
                  <span>Four Tailored Operational Workspaces</span>
                </div>
                <div className="bg-white p-3.5 rounded-xl border border-[#d7e1e7] flex items-center justify-between gap-2">
                  <div>
                    <div className="text-xs font-bold text-brand-700">Control Room Workspace</div>
                    <div className="text-[11px] text-[#60717d]">Circle-Wide Monitoring, City GIS & Dispatch</div>
                  </div>
                  <span className="text-[10px] font-mono text-brand-700 bg-brand-50 px-2.5 py-0.5 rounded-full border border-brand-200">ALL</span>
                </div>
                <div className="bg-white p-3.5 rounded-xl border border-slate-200 flex items-center justify-between gap-2">
                  <div>
                    <div className="text-xs font-bold text-emerald-700">Field Operations Workspace</div>
                    <div className="text-[11px] text-slate-500">Division GIS, Transformer & Pole Maintenance</div>
                  </div>
                  <span className="text-[10px] font-mono text-emerald-700 bg-emerald-50 px-2.5 py-0.5 rounded-full border border-emerald-200">NORTH / SOUTH</span>
                </div>
                <div className="bg-white p-3.5 rounded-xl border border-slate-200 flex items-center justify-between gap-2">
                  <div>
                    <div className="text-xs font-bold text-sky-700">Customer Operations Desk</div>
                    <div className="text-[11px] text-slate-500">Consumer Status, Outage Inquiry & Complaints</div>
                  </div>
                  <span className="text-[10px] font-mono text-sky-700 bg-sky-50 px-2.5 py-0.5 rounded-full border border-sky-200">PII MINIMIZED</span>
                </div>
                <div className="bg-white p-3.5 rounded-xl border border-slate-200 flex items-center justify-between gap-2">
                  <div>
                    <div className="text-xs font-bold text-amber-800">Governance & Audit Workspace</div>
                    <div className="text-[11px] text-slate-500">Trace Inspection, Policy Audits & Provenance</div>
                  </div>
                  <span className="text-[10px] font-mono text-amber-800 bg-amber-50 px-2.5 py-0.5 rounded-full border border-amber-200">READ-ONLY</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Security & Invariants Section */}
      <section id="security" className="py-20 px-6 border-b border-[#d7e1e7] bg-[#f1f5f7]">
        <div className="max-w-6xl mx-auto">
          <div className="text-center max-w-2xl mx-auto mb-14">
            <h2 className="text-xs font-mono uppercase tracking-widest text-brand-600 mb-2 font-bold">Safety Invariants</h2>
            <h3 className="text-3xl sm:text-4xl font-bold text-[#172630] tracking-tight">
              Deterministic Security & Safety Guardrails
            </h3>
            <p className="text-[#60717d] text-sm mt-3">
              Designed according to strict utility engineering safety standards with zero operational write risk in Phase 1.
            </p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            <div className="bg-white border border-[#d7e1e7] p-6 rounded-2xl shadow-sm">
              <Lock className="w-8 h-8 text-brand-600 mb-4" />
              <h4 className="text-base font-bold text-slate-900 mb-2">Strictly Read-Only (Phase 1)</h4>
              <p className="text-xs text-slate-600 leading-relaxed">
                Phase 1 is strictly read-only. No live SCADA breaker write-backs, remote tripping, or crew dispatch
                mutations can be triggered through the platform.
              </p>
            </div>
            <div className="bg-white border border-slate-200 p-6 rounded-2xl shadow-sm">
              <ShieldCheck className="w-8 h-8 text-emerald-600 mb-4" />
              <h4 className="text-base font-bold text-slate-900 mb-2">Division Fail-Closed RBAC</h4>
              <p className="text-xs text-slate-600 leading-relaxed">
                Field engineers are strictly restricted to their assigned geographical divisions. Cross-division
                queries fail closed with HTTP 403 before any database data is queried.
              </p>
            </div>
            <div className="bg-white border border-slate-200 p-6 rounded-2xl shadow-sm">
              <FileCheck2 className="w-8 h-8 text-amber-600 mb-4" />
              <h4 className="text-base font-bold text-slate-900 mb-2">No Synthesized Restoration</h4>
              <p className="text-xs text-slate-600 leading-relaxed">
                In compliance with electrical utility safety guidelines, estimated restoration times are never
                synthesized, hallucinated, or guessed if unrecorded in OMS.
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* About Section */}
      <section id="about" className="py-20 px-6 border-b border-[#d7e1e7] bg-white">
        <div className="max-w-4xl mx-auto text-center">
          <h2 className="text-xs font-mono uppercase tracking-widest text-brand-600 mb-2 font-bold">Platform Overview</h2>
          <h3 className="text-2xl sm:text-3xl font-bold text-[#172630] mb-4">Utility Ontology Engine</h3>
          <p className="text-[#60717d] text-sm leading-relaxed mb-8">
            The Utility Ontology Engine is an enterprise-grade platform uniting semantic knowledge graphs, geospatial
            network topology, and deterministic generative AI gateways for electric power distribution utilities.
          </p>
          <button
            onClick={onNavigateLogin}
            className="inline-flex items-center gap-2 bg-brand-600 hover:bg-brand-700 text-white font-semibold text-sm px-6 py-3 rounded-xl transition-all shadow-sm"
          >
            <span>Proceed to Simulated Demo Sign-In</span>
            <ArrowRight className="w-4 h-4" />
          </button>
        </div>
      </section>

      {/* Footer */}
      <footer className="py-8 px-6 bg-[#14232d] text-slate-300 text-xs">
        <div className="max-w-6xl mx-auto flex flex-col md:flex-row items-center justify-between gap-4">
          <div className="flex items-center gap-2">
            <Cpu className="w-4 h-4 text-accent-400" />
            <span className="font-semibold text-white">Utility Ontology Engine</span>
            <span>· Distribution Grid Intelligence Platform</span>
          </div>
          <div className="text-slate-400 text-center md:text-right">
            <span>Demonstration Environment · Synthetic Visakhapatnam Network Model · Phase 1 Read-Only</span>
          </div>
        </div>
      </footer>
    </div>
  );
};
