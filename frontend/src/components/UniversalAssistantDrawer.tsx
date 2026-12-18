import React, { useEffect, useState, useRef } from 'react';
import { X, Bot, Sparkles, GripVertical } from 'lucide-react';
import { DemoProfile } from '../types/auth';
import { ChatMessage, GatewayQueryResponse } from '../types/gateway';
import { AssistantFeatureSelection, ConversationalPanel } from './ConversationalPanel';

interface UniversalAssistantDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  currentProfile: DemoProfile;
  activeTab: string;
  activeTabLabel: string;
  contextSummary?: string;
  messages: ChatMessage[];
  isLoading: boolean;
  onSendMessage: (query: string) => Promise<void>;
  onInspectEvidence: (response: GatewayQueryResponse) => void;
  onLocateAsset?: (assetId: string, lat?: number, lon?: number) => void;
  onSelectAuditLog?: (requestId: string) => void;
  onNavigateFeature?: (targetTab: string, selection?: AssistantFeatureSelection) => void;
}

const MIN_DRAWER_WIDTH = 340;
const MAX_DRAWER_WIDTH = 680;
const DEFAULT_DRAWER_WIDTH = 420;

export const UniversalAssistantDrawer: React.FC<UniversalAssistantDrawerProps> = ({
  isOpen,
  onClose,
  currentProfile,
  activeTab,
  activeTabLabel,
  contextSummary,
  messages,
  isLoading,
  onSendMessage,
  onInspectEvidence,
  onLocateAsset,
  onSelectAuditLog,
  onNavigateFeature,
}) => {
  const [drawerWidth, setDrawerWidth] = useState<number>(DEFAULT_DRAWER_WIDTH);
  const [isResizing, setIsResizing] = useState(false);
  const [isDesktop, setIsDesktop] = useState(() => {
    if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
      return window.matchMedia('(min-width: 1024px)').matches;
    }
    return true;
  });
  const dragStartRef = useRef<{ x: number; width: number } | null>(null);

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(min-width: 1024px)');
    const handleChange = (e: MediaQueryListEvent) => setIsDesktop(e.matches);
    setIsDesktop(mq.matches);
    mq.addEventListener('change', handleChange);
    return () => mq.removeEventListener('change', handleChange);
  }, []);

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  useEffect(() => {
    if (!isResizing) return;
    const onMouseMove = (e: MouseEvent) => {
      if (!dragStartRef.current) return;
      const delta = dragStartRef.current.x - e.clientX;
      const next = Math.min(
        MAX_DRAWER_WIDTH,
        Math.max(MIN_DRAWER_WIDTH, dragStartRef.current.width + delta)
      );
      setDrawerWidth(next);
    };
    const onMouseUp = () => {
      setIsResizing(false);
      dragStartRef.current = null;
    };
    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);
    return () => {
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
    };
  }, [isResizing]);

  if (!isOpen) return null;

  return (
    <>
      {/* Narrow viewport backdrop behind mobile full-screen assistant */}
      <div
        data-testid="assistant-drawer-backdrop"
        onClick={onClose}
        className="fixed inset-0 bg-slate-950/45 backdrop-blur-[1px] z-[1190] lg:hidden"
      />

      <aside
        data-testid="universal-assistant-drawer"
        aria-label="Universal Grid AI Assistant"
        style={isDesktop ? { width: `${drawerWidth}px` } : undefined}
        className="fixed inset-0 lg:static lg:inset-auto w-full h-full lg:h-auto z-[1200] lg:z-auto bg-white border-l border-[#d7e1e7] flex flex-row shadow-2xl lg:shadow-none shrink-0 min-h-0 max-w-full"
      >
        {/* Desktop Drag-to-Resize Handle */}
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize AI Assistant panel"
          aria-valuemin={MIN_DRAWER_WIDTH}
          aria-valuemax={MAX_DRAWER_WIDTH}
          aria-valuenow={drawerWidth}
          tabIndex={0}
          onMouseDown={(e) => {
            dragStartRef.current = { x: e.clientX, width: drawerWidth };
            setIsResizing(true);
          }}
          onKeyDown={(e) => {
            if (e.key === 'ArrowLeft') {
              setDrawerWidth((w) => Math.min(MAX_DRAWER_WIDTH, w + 24));
            } else if (e.key === 'ArrowRight') {
              setDrawerWidth((w) => Math.max(MIN_DRAWER_WIDTH, w - 24));
            }
          }}
          className={`hidden lg:flex w-1.5 cursor-col-resize items-center justify-center bg-[#f1f5f7] hover:bg-brand-100 border-r border-[#d7e1e7] transition-colors shrink-0 select-none focus:outline-none focus:bg-brand-200 ${
            isResizing ? 'bg-brand-200' : ''
          }`}
          title="Drag or press Arrow keys to resize AI Assistant"
        >
          <GripVertical className="w-3 h-3 text-[#60717d]" />
        </div>

        <div className="flex-1 flex flex-col min-w-0 min-h-0">
          {/* Drawer Header with Unclipped Title & Active Feature Context */}
          <div className="px-4 py-3 bg-[#f8fbfc] border-b border-[#d7e1e7] flex items-center justify-between gap-2 shrink-0">
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="w-8 h-8 rounded-lg bg-gradient-to-tr from-brand-600 to-accent-500 flex items-center justify-center text-white shadow-xs shrink-0">
                <Bot className="w-4 h-4" />
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="text-sm font-bold text-[#172630] whitespace-nowrap">Grid AI Assistant</span>
                  <span className="inline-flex items-center gap-1 text-[10px] font-semibold px-2 py-0.5 rounded-md bg-brand-50 text-brand-700 border border-brand-200 whitespace-nowrap">
                    <Sparkles className="w-2.5 h-2.5" />
                    {activeTabLabel}
                  </span>
                </div>
                <div className="flex items-center gap-1.5 mt-0.5">
                  <span className="w-1.5 h-1.5 rounded-full bg-accent-500 shrink-0" />
                  <p className="text-[11px] text-[#475864] truncate">
                    {contextSummary ? `Context: ${contextSummary}` : 'Grounded Semantic Gateway'}
                  </p>
                </div>
              </div>
            </div>

            <button
              type="button"
              data-testid="close-assistant-drawer-btn"
              aria-label="Close AI Assistant"
              onClick={onClose}
              className="p-1.5 rounded-lg text-[#475864] hover:text-[#172630] hover:bg-slate-200/70 border border-transparent hover:border-[#d7e1e7] transition-colors shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500"
              title="Collapse Assistant (Esc)"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          {/* Shared ConversationalPanel Instance */}
          <div className="flex-1 overflow-hidden flex flex-col min-h-0 bg-[#f8fbfc]">
            <ConversationalPanel
              currentProfile={currentProfile}
              activeTab={activeTab}
              messages={messages}
              isLoading={isLoading}
              onSendMessage={onSendMessage}
              onInspectEvidence={onInspectEvidence}
              onLocateAsset={onLocateAsset}
              onSelectAuditLog={onSelectAuditLog}
              onNavigateFeature={onNavigateFeature}
            />
          </div>
        </div>
      </aside>
    </>
  );
};
