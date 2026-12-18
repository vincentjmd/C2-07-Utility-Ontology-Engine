import React, { useState, useRef, useEffect, useMemo } from 'react';
import {
  Send,
  Mic,
  MicOff,
  AlertTriangle,
  FileText,
  MapPin,
  CheckCircle2,
  Clock,
  ShieldAlert,
  Sparkles,
  Info,
  HelpCircle,
  ChevronDown,
  ChevronRight,
  Code2,
} from 'lucide-react';
import { ChatMessage, GatewayQueryResponse } from '../types/gateway';
import { DemoProfile } from '../types/auth';
import { StructuredResultView } from './StructuredResultView';
import {
  MarkdownText,
  ResponseMetadataBar,
  extractEvidenceMeta,
  extractRawToolData,
  getConciseExplanationText,
  getResponseHeading,
} from './assistant';

export interface AssistantFeatureSelection {
  consumerId?: string;
  workOrderId?: string;
  complaintId?: string;
  assetId?: string;
}

interface ConversationalPanelProps {
  currentProfile: DemoProfile;
  activeTab?: string;
  messages: ChatMessage[];
  isLoading: boolean;
  onSendMessage: (query: string) => Promise<void>;
  onInspectEvidence: (response: GatewayQueryResponse) => void;
  onLocateAsset?: (assetId: string, lat?: number, lon?: number) => void;
  onSelectAuditLog?: (requestId: string) => void;
  onNavigateFeature?: (targetTab: string, selection?: AssistantFeatureSelection) => void;
}

const ExpandableTechnicalTrace: React.FC<{ response: GatewayQueryResponse }> = ({ response }) => {
  const [expanded, setExpanded] = useState(false);

  return (
    <div className="border border-slate-200 rounded-xl bg-slate-50/70 overflow-hidden">
      <button
        type="button"
        onClick={() => setExpanded((p) => !p)}
        className="w-full px-3 py-2 flex items-center justify-between text-[11px] font-semibold text-slate-600 hover:text-slate-900 hover:bg-slate-100/70 transition-colors"
      >
        <span className="flex items-center gap-1.5">
          <Code2 className="w-3.5 h-3.5 text-brand-600" />
          <span>Technical Execution Trace & Scope Details</span>
        </span>
        {expanded ? <ChevronDown className="w-3.5 h-3.5" /> : <ChevronRight className="w-3.5 h-3.5" />}
      </button>
      {expanded && (
        <div className="p-3 border-t border-slate-200 bg-white space-y-2 text-[11px]">
          <div className="grid grid-cols-2 gap-2 font-mono text-slate-600">
            <div>
              <span className="text-slate-400 block text-[10px]">Request ID</span>
              <span className="text-slate-900 font-semibold break-all">{response.request_id}</span>
            </div>
            <div>
              <span className="text-slate-400 block text-[10px]">Policy / Status</span>
              <span className="text-slate-900 font-semibold">
                {response.policy_decision} · {response.overall_status || (response.policy_decision === 'DENY' ? 'DENIED' : 'SUCCESS')}
              </span>
            </div>
          </div>
          <pre className="p-2.5 rounded-lg bg-[#14232d] text-accent-100 text-[10px] font-mono overflow-x-auto max-h-48 leading-relaxed">
            {JSON.stringify(
              {
                resolved_intent: response.resolved_intent,
                tools_used: response.tools_used,
                execution_time_ms: response.execution_time_ms,
                execution_trace: response.execution_trace,
                workspace_action: response.workspace_action,
              },
              null,
              2
            )}
          </pre>
        </div>
      )}
    </div>
  );
};

export const ConversationalPanel: React.FC<ConversationalPanelProps> = ({
  currentProfile,
  activeTab,
  messages,
  isLoading,
  onSendMessage,
  onInspectEvidence,
  onLocateAsset,
  onSelectAuditLog,
  onNavigateFeature,
}) => {
  const [inputText, setInputText] = useState('');
  const [isListening, setIsListening] = useState(false);
  const [speechSupported, setSpeechSupported] = useState(false);
  const [speechError, setSpeechError] = useState<string | null>(null);
  const recognitionRef = useRef<any>(null);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const SpeechRecognition =
      (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition;

    if (SpeechRecognition) {
      setSpeechSupported(true);
      const recognition = new SpeechRecognition();
      recognition.continuous = false;
      recognition.interimResults = true;
      recognition.lang = 'en-IN';

      recognition.onstart = () => {
        setIsListening(true);
        setSpeechError(null);
      };

      recognition.onresult = (event: any) => {
        let transcript = '';
        for (let i = 0; i < event.results.length; i++) {
          transcript += event.results[i][0].transcript;
        }
        setInputText(transcript);
      };

      recognition.onerror = (event: any) => {
        console.warn('Speech recognition error:', event.error);
        setIsListening(false);
        if (event.error === 'not-allowed') {
          setSpeechError('Microphone permission denied. Please allow microphone access.');
        } else if (event.error !== 'no-speech') {
          setSpeechError(`Voice input error: ${event.error}`);
        }
      };

      recognition.onend = () => {
        setIsListening(false);
      };

      recognitionRef.current = recognition;
    } else {
      setSpeechSupported(false);
    }

    return () => {
      if (recognitionRef.current) {
        try {
          recognitionRef.current.abort();
        } catch {
          // ignore
        }
      }
    };
  }, []);

  useEffect(() => {
    const lastMsg = messages[messages.length - 1];
    if (!isLoading && lastMsg?.role === 'assistant') {
      const msgEl = document.getElementById(`assistant-msg-${lastMsg.id}`);
      if (msgEl && typeof msgEl.scrollIntoView === 'function') {
        msgEl.scrollIntoView({ behavior: 'smooth', block: 'start' });
        return;
      }
    }
    messagesEndRef.current?.scrollIntoView?.({ behavior: 'smooth' });
  }, [messages, isLoading]);

  const toggleListening = () => {
    if (!speechSupported || !recognitionRef.current) return;

    if (isListening) {
      recognitionRef.current.stop();
      setIsListening(false);
    } else {
      try {
        setSpeechError(null);
        recognitionRef.current.start();
      } catch (err) {
        console.error('Failed to start speech recognition:', err);
        setIsListening(false);
      }
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!inputText.trim() || isLoading) return;

    if (isListening && recognitionRef.current) {
      recognitionRef.current.stop();
      setIsListening(false);
    }

    const query = inputText.trim();
    setInputText('');
    await onSendMessage(query);
  };

  const handleChipClick = (query: string) => {
    setInputText(query);
  };

  const quickChips = useMemo(() => {
    const key = currentProfile.key;
    const role = currentProfile.role;

    if (activeTab === 'dashboard') {
      return [
        { label: 'Grid KPIs & SAIFI/SAIDI', query: 'Summarize grid KPIs and SAIFI/SAIDI reliability indices' },
        { label: 'Outages by Division', query: 'Compare active outages across divisions' },
        { label: 'Grid Asset Inventory', query: 'How many substations, feeders, transformers, and poles are in the grid?' },
      ];
    }
    if (activeTab === 'workorders') {
      const isSouth = key === 'field_engineer_south';
      const divLabel = isSouth ? 'South' : 'North';
      return [
        { label: `Open Work Orders (${divLabel})`, query: `Show open work orders in ${divLabel}` },
        { label: `High Priority (${divLabel})`, query: `Show HIGH priority open work orders in ${divLabel}` },
        isSouth
          ? { label: 'Gajuwaka Transformers', query: 'Show distribution transformers in Gajuwaka' }
          : { label: 'Inspect WO-VSP-0103', query: 'Inspect work order WO-VSP-0103' },
      ];
    }
    if (activeTab === 'complaints') {
      return [
        { label: 'Open Complaints Summary', query: 'Summarize open customer complaints by category' },
        { label: 'No-Power Complaints', query: 'Show open NO_POWER complaints' },
        { label: 'Check CMP-VSP-00001', query: 'Check complaint CMP-VSP-00001' },
      ];
    }
    if (activeTab === 'connections') {
      return [
        { label: 'Directory Overview', query: 'Show consumer directory summary across divisions' },
        { label: 'Pending Pole Allocations', query: 'Search consumer directory for pending pole allocations' },
        { label: 'Connected Outage Impact', query: 'How many connected consumers currently have an upstream outage?' },
      ];
    }
    if (activeTab === 'supplypath' || (role === 'customer_service' && activeTab === 'topology')) {
      return [
        { label: 'Supply Path CONS-VSP-0000001', query: 'Trace upstream network path for consumer CONS-VSP-0000001' },
        { label: 'Supply Path CONS-VSP-0003671', query: 'Find consumer 3671, show its supply path and explain its upstream outage status' },
        { label: 'Check Consumer Outage', query: 'What is the current outage status for consumer CONS-VSP-0000001?' },
      ];
    }
    if (activeTab === 'topology') {
      if (role === 'field_engineer') {
        if (key === 'field_engineer_south') {
          return [
            { label: 'Trace CONS-VSP-0007201', query: 'Trace upstream network path for consumer CONS-VSP-0007201' },
            { label: 'DTS-VSP-0181 Hierarchy', query: 'Trace upstream hierarchy for transformer DTS-VSP-0181' },
            { label: 'Substation SUB-VSP-003', query: 'Show downstream network for substation SUB-VSP-003' },
          ];
        }
        return [
          { label: 'Trace CONS-VSP-0003601', query: 'Trace upstream network path for consumer CONS-VSP-0003601' },
          { label: 'DTS-VSP-0091 Hierarchy', query: 'Trace upstream hierarchy for transformer DTS-VSP-0091' },
          { label: 'Substation SUB-VSP-002', query: 'Show downstream network for substation SUB-VSP-002' },
        ];
      }
      return [
        { label: 'Trace CONS-VSP-0000001', query: 'Trace upstream network path for consumer CONS-VSP-0000001' },
        { label: 'DTS-VSP-0091 Hierarchy', query: 'Trace upstream hierarchy for transformer DTS-VSP-0091' },
        { label: 'Feeder FDR-VSP-001 Tree', query: 'Show downstream network for feeder FDR-VSP-001' },
      ];
    }
    if (activeTab === 'audit' || activeTab === 'audit_log' || activeTab === 'governance') {
      return [
        { label: 'Audit Summary', query: 'Summarize gateway audit log decisions and recent queries' },
        { label: 'Denied Queries', query: 'Show recent denied queries and top denial reasons' },
        { label: 'Schema Provenance', query: 'Which PostgreSQL schemas and row counts back this system?' },
      ];
    }
    if (activeTab === 'provenance') {
      return [
        { label: 'Schema Row Counts', query: 'Which PostgreSQL schemas and row counts back this system?' },
        { label: 'Synthetic Data Disclosure', query: 'Who are you and what data does this system use?' },
        { label: 'Audit Trail Health', query: 'Summarize gateway audit log decisions' },
      ];
    }

    if (key === 'field_engineer_south') {
      return [
        { label: 'Total Active Outages', query: 'Total active outages in south' },
        { label: 'Active and Restored', query: 'Show active and restored incidents in South' },
        { label: 'Substation Downstream', query: 'Show downstream network for substation SUB-VSP-003' },
        { label: 'Gajuwaka Transformers', query: 'Show distribution transformers in Gajuwaka' },
        { label: 'DTS-VSP-0181 Poles', query: 'List downstream poles for transformer DTS-VSP-0181' },
        { label: 'Field Permissions', query: 'What can a Field Engineer inspect?' },
      ];
    }

    if (key === 'field_engineer_north' || role === 'field_engineer') {
      return [
        { label: 'Total Active Outages', query: 'Total active outages in north' },
        { label: 'Active and Restored', query: 'Show active and restored incidents in North' },
        { label: 'Substation Downstream', query: 'Show downstream network for substation SUB-VSP-002' },
        { label: 'Madhurawada Transformers', query: 'Show distribution transformers in Madhurawada' },
        { label: 'DTS-VSP-0091 Poles', query: 'List downstream poles for transformer DTS-VSP-0091' },
        { label: 'Field Permissions', query: 'What can a Field Engineer inspect?' },
      ];
    }

    if (role === 'customer_service') {
      return [
        { label: 'Normal Outage Status', query: 'What is the current outage status for consumer CONS-VSP-0000001?' },
        { label: 'Discrepancy Status', query: 'What is the current outage status for consumer CONS-VSP-0000002?' },
        { label: 'Trace Upstream Path', query: 'Trace upstream network path for consumer CONS-VSP-0000001' },
        { label: 'Customer Scope', query: 'What can Customer Service access?' },
        { label: 'System Identity & Sources', query: 'Who are you and what data does this system use?' },
      ];
    }

    if (role === 'auditor') {
      return [
        { label: 'Auditor Permissions', query: 'What can an Auditor view?' },
        { label: 'Audit Summary', query: 'Show recent denied queries and audit log breakdown' },
        { label: 'Schema Provenance', query: 'Which PostgreSQL schemas and row counts back this system?' },
        { label: 'Audit Outage Query', query: 'What is the current outage status for consumer CONS-VSP-0000002?' },
        { label: 'Trace Consumer Path', query: 'Trace upstream network path for consumer CONS-VSP-0000001' },
      ];
    }

    return [
      { label: 'Outages by Division', query: 'Compare active outages across divisions' },
      { label: 'Which Has More Outages?', query: 'Which division has more active outages?' },
      { label: 'Active Outages North', query: 'What are the total active outages in north?' },
      { label: 'Feeder FDR-VSP-001 Tree', query: 'Show downstream network for feeder FDR-VSP-001' },
      { label: 'Substation SUB-VSP-001', query: 'Get downstream hierarchy for substation SUB-VSP-001' },
      { label: 'Trace CONS-VSP-0000001', query: 'Trace upstream network path for consumer CONS-VSP-0000001' },
      { label: 'Pending Allocation', query: 'How many consumer accounts are pending pole allocation?' },
      { label: 'Discrepancy Status', query: 'What is the current outage status for consumer CONS-VSP-0000002?' },
    ];
  }, [currentProfile.key, currentProfile.role, activeTab]);

  return (
    <div className="flex flex-col h-full bg-white overflow-hidden">
      {/* Sub-header metadata bar */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 bg-slate-50/80 border-b border-slate-200/80">
        <div className="flex items-center gap-2 min-w-0">
          <div className="p-1.5 bg-brand-50 text-brand-600 rounded-lg border border-brand-200 shrink-0">
            <Sparkles className="w-3.5 h-3.5" />
          </div>
          <div className="min-w-0">
            <h2 className="text-xs font-bold text-[#172630] truncate">Conversational Operations Assistant</h2>
            <p className="text-[10px] text-[#60717d] truncate">Deterministic Tool Invocation • Zero Direct SQL • Read-Only</p>
          </div>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          <span className="text-[10px] px-2 py-0.5 rounded-full border border-brand-200 bg-brand-50 text-brand-700 font-mono font-semibold">
            {currentProfile.role}
          </span>
          <span className="text-[10px] px-2 py-0.5 rounded-full border border-slate-200 bg-white text-slate-600 font-mono">
            Scope: {currentProfile.division_scope}
          </span>
        </div>
      </div>

      {/* Messages Stream */}
      <div className="flex-1 min-h-[240px] overflow-y-auto p-4 space-y-4 bg-[#f8fafc]">
        {messages.length === 0 && (
          <div className="flex flex-col items-center justify-center h-full text-center p-5">
            <div className="w-12 h-12 rounded-2xl bg-brand-50 border border-brand-200 flex items-center justify-center text-brand-600 mb-3 shadow-xs">
              <Sparkles className="w-6 h-6" />
            </div>
            <h3 className="text-sm font-bold text-slate-900">Visakhapatnam Power Grid Assistant</h3>
            <p className="text-xs text-slate-600 max-w-sm mt-1.5 leading-relaxed">
              Ask questions about network hierarchy, GIS locations, outages, work orders, complaints, or audit traces.
              Every response is grounded in verified PostgreSQL operational tools.
            </p>
            <div className="mt-4 p-3 bg-amber-50 border border-amber-200 rounded-xl text-left text-xs text-amber-900 max-w-sm">
              <span className="font-semibold block mb-1">Operational Boundary Notice:</span>
              Phase 1 operates strictly in read-only analysis mode. Breaker switching, dispatch mutations,
              and database writes are permanently disabled.
            </div>
          </div>
        )}

        {messages.map((msg) => {
          const cleanAnswer = (msg.response?.summary || msg.content)
            .replace(/\s*\[CONFLICTS DETECTED:[^\]]+\]/g, '')
            .replace(/\s*Attention:\s*\d+\s*cross-system[^.]+\[[^\]]+\]\./g, '')
            .trim();
          const isClarification =
            msg.response?.operational_status === 'CLARIFICATION_REQUIRED' ||
            msg.response?.workspace_action?.outcome_expectation === 'CLARIFICATION_REQUIRED';
          const rawData = msg.response ? extractRawToolData(msg.response) : null;
          const conciseAnswer =
            msg.role === 'assistant'
              ? getConciseExplanationText(cleanAnswer, msg.response, rawData)
              : cleanAnswer;
          const heading = msg.role === 'assistant' && msg.response ? getResponseHeading(msg.response, rawData) : null;
          const hasStructuredPayload = Boolean(
            msg.response &&
              (msg.response.raw_tool_data ||
                msg.response.evidence ||
                msg.response.policy_decision === 'DENY' ||
                msg.response.overall_status === 'FAILED' ||
                msg.response.operational_status === 'UNSUPPORTED' ||
                msg.response.resolved_intent)
          );
          const evidenceMeta =
            msg.role === 'assistant' && msg.response && hasStructuredPayload
              ? extractEvidenceMeta(msg.response, currentProfile, rawData)
              : null;

          return (
            <div
              key={msg.id}
              id={msg.role === 'assistant' ? `assistant-msg-${msg.id}` : undefined}
              className={`flex flex-col ${msg.role === 'user' ? 'items-end' : 'items-start'}`}
            >
              <div className="flex items-center gap-2 mb-1 px-1">
                <span className="text-[11px] font-semibold text-slate-500">
                  {msg.role === 'user' ? 'You' : 'Utility Ontology Assistant'}
                </span>
                <span className="text-[10px] text-slate-400 font-mono">
                  {new Date(msg.timestamp).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                </span>
              </div>

              <div
                className={`max-w-[96%] rounded-2xl p-3.5 ${
                  msg.role === 'user'
                    ? 'bg-gradient-to-r from-brand-600 to-brand-700 text-white shadow-sm rounded-tr-sm'
                    : 'bg-white border border-[#d7e1e7] text-[#172630] shadow-sm rounded-tl-sm w-full'
                }`}
              >
                {/* Concise Structured Response Heading (omitted for natural-only conversation) */}
                {heading && (
                  <div className="mb-2 pb-2 border-b border-slate-100">
                    <h4 className="text-xs font-bold uppercase tracking-wider text-brand-700">
                      {heading.title}
                    </h4>
                    {heading.subtitle && (
                      <p className="text-[11px] text-[#475864] mt-0.5">{heading.subtitle}</p>
                    )}
                  </div>
                )}

                {/* Rendered Markdown Answer Body (no raw ** or ### markers) */}
                <MarkdownText
                  content={conciseAnswer}
                  variant={msg.role === 'user' ? 'dark' : 'light'}
                />

                {/* Clarification Disambiguation Card */}
                {msg.role === 'assistant' && isClarification && (
                  <div className="mt-2.5 p-2.5 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900 flex items-start gap-2">
                    <HelpCircle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
                    <span>Clarification requested before executing a tool or workspace mutation.</span>
                  </div>
                )}

                {/* Gateway Structured Response Enrichments */}
                {msg.role === 'assistant' && msg.response && (
                  <div className="mt-3 pt-3 border-t border-slate-100 space-y-3">
                    {/* Indicators Bar */}
                    {(msg.response.operational_status || msg.response.indicators) && (
                      <div className="flex flex-wrap items-center gap-1.5 text-xs">
                        {msg.response.operational_status === 'POWER_NORMAL' && (
                          ['get_consumer_outage_status', 'get_outage_details', 'get_outage_breakdown'].includes(
                            msg.response.resolved_intent || ''
                          ) ? (
                            <span className="px-2.5 py-0.5 rounded-full font-mono text-[11px] font-bold bg-emerald-50 text-emerald-700 border border-emerald-200 flex items-center gap-1">
                              <CheckCircle2 className="w-3 h-3" /> Power Supply Normal
                            </span>
                          ) : (
                            <span className="px-2.5 py-0.5 rounded-full font-mono text-[11px] font-bold bg-emerald-50 text-emerald-700 border border-emerald-200 flex items-center gap-1">
                              <CheckCircle2 className="w-3 h-3" /> Verified (Read-Only)
                            </span>
                          )
                        )}
                        {msg.response.operational_status === 'OUTAGE_ACTIVE' && (
                          <span className="px-2.5 py-0.5 rounded-full font-mono text-[11px] font-bold bg-rose-50 text-rose-700 border border-rose-200 flex items-center gap-1">
                            <AlertTriangle className="w-3 h-3 text-rose-600" /> Active Upstream Outage
                          </span>
                        )}
                        {msg.response.operational_status === 'CONFLICTS_DETECTED' && (
                          <span className="px-2.5 py-0.5 rounded-full font-mono text-[11px] font-bold bg-rose-50 text-rose-700 border border-rose-200 flex items-center gap-1">
                            <AlertTriangle className="w-3 h-3 text-rose-600" /> Conflicts Detected
                          </span>
                        )}
                        {msg.response.operational_status === 'TOPOLOGY_GAP' && (
                          <span className="px-2.5 py-0.5 rounded-full font-mono text-[11px] font-bold bg-amber-50 text-amber-800 border border-amber-200 flex items-center gap-1">
                            <AlertTriangle className="w-3 h-3 text-amber-600" /> Discontinuity
                          </span>
                        )}
                        {msg.response.operational_status === 'ACCESS_RESTRICTED' && (
                          <span className="px-2.5 py-0.5 rounded-full font-mono text-[11px] font-bold bg-rose-50 text-rose-700 border border-rose-200 flex items-center gap-1">
                            <ShieldAlert className="w-3 h-3 text-rose-600" /> Access Denied
                          </span>
                        )}
                        {msg.response.operational_status === 'SYSTEM_INFO' && (
                          <span className="px-2.5 py-0.5 rounded-full font-mono text-[11px] font-bold bg-sky-50 text-sky-700 border border-sky-200 flex items-center gap-1">
                            <Info className="w-3 h-3 text-sky-600" /> System Guidance
                          </span>
                        )}

                        {msg.response.indicators?.active_outages !== undefined && (
                          <span className="px-2 py-0.5 rounded-lg bg-slate-100 border border-slate-200 text-slate-700 font-mono text-[11px]">
                            <strong>{msg.response.indicators.active_outages}</strong> Upstream Outage Records
                          </span>
                        )}
                        {msg.response.indicators?.restored_outages !== undefined && (
                          <span className="px-2 py-0.5 rounded-lg bg-slate-100 border border-slate-200 text-slate-700 font-mono text-[11px]">
                            <strong>{msg.response.indicators.restored_outages}</strong> Restored Records
                          </span>
                        )}
                        {msg.response.indicators?.has_restoration_eta !== undefined && (
                          <span className="px-2 py-0.5 rounded-lg bg-amber-50 border border-amber-200 text-amber-800 font-mono text-[11px] flex items-center gap-1">
                            <Clock className="w-3 h-3 text-amber-600" />
                            {msg.response.indicators.has_restoration_eta ? 'ETA Published' : 'ETA Unpublished'}
                          </span>
                        )}
                        {msg.response.indicators?.complaints_count !== undefined && msg.response.indicators.complaints_count > 0 && (
                          <span className="px-2 py-0.5 rounded-lg bg-slate-100 border border-slate-200 text-slate-700 font-mono text-[11px]">
                            <strong>{msg.response.indicators.complaints_count}</strong> Complaints
                          </span>
                        )}
                        {msg.response.indicators?.work_orders_count !== undefined && msg.response.indicators.work_orders_count > 0 && (
                          <span className="px-2 py-0.5 rounded-lg bg-brand-50 border border-brand-200 text-brand-700 font-mono text-[11px]">
                            <strong>{msg.response.indicators.work_orders_count}</strong> Work Orders
                          </span>
                        )}
                      </div>
                    )}

                    {/* Deduplicated Warnings */}
                    {msg.response.alerts && msg.response.alerts.length > 0 && (
                      <div className="space-y-1.5">
                        {msg.response.alerts.map((alert, aIdx) => (
                          <div
                            key={aIdx}
                            className="p-2.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-xs flex items-center justify-between"
                          >
                            <div className="flex items-center gap-1.5">
                              <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0" />
                              <span className="font-mono font-bold text-[11px] text-amber-800">[{alert.code}]</span>
                              <span className="text-[11px]">{alert.description}</span>
                            </div>
                            <span className="px-2 py-0.5 rounded-full text-[10px] font-mono bg-amber-100 border border-amber-300 text-amber-900 shrink-0 ml-2">
                              {alert.affected_count} record(s)
                            </span>
                          </div>
                        ))}
                      </div>
                    )}

                    {/* Legacy Conflict Alert Fallback */}
                    {(!msg.response.alerts || msg.response.alerts.length === 0) &&
                      msg.response.detected_conflicts &&
                      msg.response.detected_conflicts.length > 0 && (
                        <div className="p-2.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-900 text-xs">
                          <div className="flex items-center gap-1.5 font-semibold text-rose-700 mb-1">
                            <AlertTriangle className="w-4 h-4" /> Cross-System Inconsistency Detected
                          </div>
                          <ul className="list-disc list-inside space-y-0.5 text-rose-800">
                            {msg.response.detected_conflicts.map((conflict: any, cIdx: number) => (
                              <li key={cIdx} className="font-mono text-[11px]">
                                {conflict.type}: {conflict.description}
                              </li>
                            ))}
                          </ul>
                        </div>
                      )}

                    {/* Non-synthesized ETA Notice */}
                    {((msg.response.evidence?.data?.has_active_outage && !msg.response.evidence?.data?.estimated_restoration) ||
                      (msg.response.indicators?.has_restoration_eta === false && msg.response.operational_status === 'OUTAGE_ACTIVE')) && (
                      <div className="p-2.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-xs flex items-center gap-2">
                        <Clock className="w-4 h-4 shrink-0 text-amber-600" />
                        <span>
                          <strong>Restoration ETA:</strong> Not estimated. In compliance with safety standards,
                          estimated restoration times are never synthesized or fabricated if absent from OMS.
                        </span>
                      </div>
                    )}

                    {/* Network Context Breadcrumb */}
                    {msg.response.network_context && Object.keys(msg.response.network_context).length > 0 && (
                      <div className="bg-slate-50 border border-slate-200 rounded-xl p-2.5 text-xs space-y-1">
                        <span className="text-[10px] uppercase font-bold text-slate-500 block tracking-wider">
                          Connected Upstream Network Path
                        </span>
                        <div className="flex flex-wrap items-center gap-1.5 text-xs font-mono text-slate-700">
                          {msg.response.network_context.feeder_name && (
                            <>
                              <span className="text-brand-700 font-semibold">{msg.response.network_context.feeder_name}</span>
                              <span className="text-slate-400 font-sans">&rarr;</span>
                            </>
                          )}
                          {msg.response.network_context.transformer_code && (
                            <>
                              <span className="text-sky-700 font-semibold">{msg.response.network_context.transformer_code}</span>
                              <span className="text-slate-400 font-sans">&rarr;</span>
                            </>
                          )}
                          {msg.response.network_context.pole_code && (
                            <>
                              <span className="text-emerald-700 font-semibold">{msg.response.network_context.pole_code}</span>
                              <span className="text-slate-400 font-sans">&rarr;</span>
                            </>
                          )}
                          {msg.response.network_context.meter_number && (
                            <>
                              <span className="text-amber-700 font-semibold">Meter: {msg.response.network_context.meter_number}</span>
                              <span className="text-slate-400 font-sans">&rarr;</span>
                            </>
                          )}
                          {msg.response.network_context.customer_id && (
                            <span className="text-slate-900 font-bold">{msg.response.network_context.customer_id}</span>
                          )}
                        </div>
                      </div>
                    )}

                    {/* Query-Specific Detailed Evidence Presentation */}
                    {hasStructuredPayload && (
                      <StructuredResultView
                        response={msg.response}
                        currentProfile={currentProfile}
                        onInspectEvidence={onInspectEvidence}
                        onLocateAsset={onLocateAsset}
                        onSelectAuditLog={onSelectAuditLog}
                        onSendFollowUp={(q) => onSendMessage(q)}
                        onNavigateFeature={onNavigateFeature}
                      />
                    )}

                    {/* Separated Verified Evidence & Policy Metadata Strip */}
                    {evidenceMeta && (
                      <ResponseMetadataBar
                        meta={evidenceMeta}
                        onSelectAuditLog={onSelectAuditLog}
                      />
                    )}

                    {/* Verified Provenance & Sync Strip */}
                    <div className="flex flex-wrap items-center gap-1.5 pt-2 border-t border-slate-100 text-xs">
                      <span className="text-[10px] text-slate-500 font-semibold">Tool:</span>
                      {msg.response.tools_used && msg.response.tools_used.length > 0 ? (
                        msg.response.tools_used.map((tool: string, idx: number) => (
                          <span
                            key={idx}
                            className="px-2 py-0.5 rounded-md bg-brand-50 border border-brand-200 font-mono text-[11px] text-brand-700"
                          >
                            {tool}
                          </span>
                        ))
                      ) : (
                        <span className="px-2 py-0.5 rounded-md bg-slate-100 border border-slate-200 font-mono text-[11px] text-slate-600">
                          {msg.response.resolved_intent || 'None (Context-Aware Engine)'}
                        </span>
                      )}

                      {msg.response.grounded && msg.response.evidence !== null && (
                        <span className="flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-700 text-[11px] font-semibold ml-auto">
                          <CheckCircle2 className="w-3 h-3" /> Grounded Evidence
                        </span>
                      )}

                      {msg.workspace_action_result && (
                        <span
                          data-testid="workspace-sync-badge"
                          title={msg.workspace_action_result.summary}
                          className={`px-2 py-0.5 rounded-full font-mono text-[10px] font-semibold border ${
                            msg.workspace_action_result.status === 'APPLIED'
                              ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                              : msg.workspace_action_result.status === 'CLARIFICATION_REQUIRED'
                              ? 'bg-amber-50 text-amber-800 border-amber-200'
                              : msg.workspace_action_result.status === 'DENIED' ||
                                msg.workspace_action_result.status === 'FAILED'
                              ? 'bg-rose-50 text-rose-700 border-rose-200'
                              : 'bg-slate-100 text-slate-600 border-slate-200'
                          }`}
                        >
                          Workspace Sync: {msg.workspace_action_result.status}
                        </span>
                      )}
                    </div>

                    {/* Action Buttons + Audit Request Link */}
                    <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        {msg.response.evidence && (
                          <button
                            type="button"
                            onClick={() => onInspectEvidence(msg.response!)}
                            className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-brand-600 hover:bg-brand-700 text-white transition-colors font-semibold shadow-xs"
                          >
                            <FileText className="w-3.5 h-3.5" /> Inspect Evidence
                          </button>
                        )}

                        {msg.response.evidence?.features?.length > 0 && onLocateAsset && (
                          <button
                            type="button"
                            onClick={() => {
                              const feat = msg.response?.evidence?.features[0];
                              if (feat && feat.geometry?.coordinates) {
                                onLocateAsset(feat.id, feat.geometry.coordinates[1], feat.geometry.coordinates[0]);
                              }
                            }}
                            className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-50 hover:bg-emerald-100 text-emerald-800 border border-emerald-200 transition-colors font-semibold"
                          >
                            <MapPin className="w-3.5 h-3.5 text-emerald-600" /> View on Map
                          </button>
                        )}
                      </div>

                      {msg.response.request_id && (
                        onSelectAuditLog ? (
                          <button
                            type="button"
                            onClick={() => onSelectAuditLog(msg.response?.request_id || '')}
                            className="inline-flex items-center text-[11px] font-mono text-[#60717d] hover:text-brand-700 transition-colors underline decoration-dotted underline-offset-2 leading-normal py-0.5"
                            title="View audit trail for this query"
                          >
                            Req ID: {msg.response.request_id.slice(0, 8)}... ({msg.response.execution_time_ms}ms)
                          </button>
                        ) : (
                          <span
                            className="text-[11px] font-mono text-slate-500"
                            title={`Request ID: ${msg.response.request_id}`}
                          >
                            Req ID: {msg.response.request_id.slice(0, 8)}... ({msg.response.execution_time_ms}ms)
                          </span>
                        )
                      )}
                    </div>

                    {/* Expandable Technical Trace JSON */}
                    <ExpandableTechnicalTrace response={msg.response} />
                  </div>
                )}
              </div>
            </div>
          );
        })}

        {isLoading && (
          <div className="flex flex-col items-start">
            <div className="flex items-center gap-2 mb-1 px-1">
              <span className="text-[11px] font-semibold text-slate-500">Utility Ontology Assistant</span>
            </div>
            <div className="bg-white border border-brand-200 rounded-2xl p-3.5 text-[#172630] flex items-center gap-3 shadow-xs">
              <div className="w-4 h-4 border-2 border-brand-600 border-t-transparent rounded-full animate-spin" />
              <span className="text-xs font-mono">Evaluating policy and executing deterministic database tools...</span>
            </div>
          </div>
        )}

        <div ref={messagesEndRef} />
      </div>

      {/* Speech Error Banner */}
      {speechError && (
        <div className="px-3 py-1.5 bg-rose-50 border-t border-rose-200 text-rose-700 text-xs flex items-center justify-between">
          <span className="flex items-center gap-1.5">
            <AlertTriangle className="w-3.5 h-3.5 text-rose-600" />
            {speechError}
          </span>
          <button
            onClick={() => setSpeechError(null)}
            className="text-rose-700 hover:text-rose-900 text-xs font-bold px-1"
          >
            &times;
          </button>
        </div>
      )}

      {/* Quick Suggested Query Pills Strip (wraps cleanly without right-edge clipping) */}
      <div className="flex flex-wrap items-center gap-1.5 px-3 py-2 bg-white border-t border-[#d7e1e7] text-xs">
        <span className="text-[#60717d] flex items-center gap-1 text-[11px] font-semibold shrink-0">
          <Info className="w-3 h-3 text-accent-500" /> Quick queries:
        </span>
        {quickChips.map((chip, idx) => (
          <button
            key={idx}
            type="button"
            onClick={() => handleChipClick(chip.query)}
            className="px-2.5 py-1 rounded-full bg-[#f1f5f7] hover:bg-brand-50 text-[#172630] hover:text-brand-700 border border-[#d7e1e7] hover:border-brand-200 transition-colors font-medium text-[11px]"
          >
            {chip.label}
          </button>
        ))}
      </div>

      {/* Input Area */}
      <div className="p-3 bg-white border-t border-slate-200">
        <form onSubmit={handleSubmit} className="flex items-center gap-2">
          <button
            type="button"
            onClick={toggleListening}
            disabled={!speechSupported || isLoading}
            title={
              !speechSupported
                ? 'Web Speech API is not supported in this browser. Use keyboard input.'
                : isListening
                ? 'Listening... Click to stop'
                : 'Click to speak via Web Speech API'
            }
            className={`p-2.5 rounded-xl border transition-all ${
              isListening
                ? 'bg-rose-50 border-rose-300 text-rose-600 animate-pulse'
                : speechSupported
                ? 'bg-slate-50 border-slate-200 text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                : 'bg-slate-50 border-slate-200 text-slate-300 cursor-not-allowed'
            }`}
          >
            {isListening ? <Mic className="w-4 h-4" /> : <MicOff className="w-4 h-4" />}
          </button>

          <input
            type="text"
            data-testid="assistant-chat-input"
            value={inputText}
            onChange={(e) => setInputText(e.target.value)}
            placeholder={
              isListening
                ? 'Listening... Speak your operational question'
                : 'Ask a power grid operational question or select a quick query...'
            }
            disabled={isLoading}
            className="flex-1 bg-slate-50 border border-[#d7e1e7] rounded-xl px-3.5 py-2 text-sm text-[#172630] placeholder-slate-400 focus:outline-none focus:bg-white focus:border-brand-600 focus:ring-2 focus:ring-brand-500/20"
          />

          <button
            type="submit"
            aria-label="Send query"
            disabled={isLoading || !inputText.trim()}
            className="p-2.5 bg-brand-600 hover:bg-brand-700 disabled:bg-slate-200 disabled:text-slate-400 text-white rounded-xl transition-colors font-medium flex items-center justify-center shadow-xs"
          >
            <Send className="w-4 h-4" />
          </button>
        </form>

        <div className="flex items-center justify-between mt-1.5 px-1 text-[10px] text-slate-400 font-mono">
          <span>
            {speechSupported
              ? isListening
                ? 'Microphone active · Indian English'
                : 'Speech recognition ready'
              : 'Keyboard input mode'}
          </span>
          <span>Enter to send</span>
        </div>
      </div>
    </div>
  );
};
