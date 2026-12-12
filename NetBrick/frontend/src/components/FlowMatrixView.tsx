import { useCallback, useEffect, useRef, useState } from "react";
import type { AnalysisResult, BlockSpec, IRDocument } from "../types";

interface FlowMatrixViewProps {
  open: boolean;
  ir: IRDocument;
  catalog: BlockSpec[];
  analysis: AnalysisResult | null;
  focusNodeId?: string | null;
  view?: { kind: string; label: string };
  onClose: () => void;
}

export function FlowMatrixView({
  open,
  ir,
  catalog,
  analysis,
  focusNodeId,
  view,
  onClose,
}: FlowMatrixViewProps) {
  const frameRef = useRef<HTMLIFrameElement>(null);
  const [ready, setReady] = useState(false);

  const send = useCallback(() => {
    const frame = frameRef.current;
    if (!frame?.contentWindow) return;
    frame.contentWindow.postMessage(
      {
        type: "flowmatrix:ir",
        payload: {
          ir,
          catalog: catalog.map((block) => ({
            op: block.op,
            label: block.label,
            category: block.category,
          })),
          analysis,
          focusNodeId: focusNodeId || null,
          view: view || null,
        },
      },
      window.location.origin,
    );
  }, [analysis, catalog, focusNodeId, ir, view]);

  useEffect(() => {
    if (!open) {
      setReady(false);
      return;
    }
    const handleMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      if (event.data?.type === "flowmatrix:ready") {
        setReady(true);
        send();
      }
      if (event.data?.type === "flowmatrix:close") {
        onClose();
      }
    };
    window.addEventListener("message", handleMessage);
    return () => window.removeEventListener("message", handleMessage);
  }, [onClose, open, send]);

  useEffect(() => {
    if (open && ready) send();
  }, [open, ready, send]);

  if (!open) return null;

  return (
    <div className="flowmatrix-overlay" role="dialog" aria-label="FlowMatrix C 计算图">
      <iframe
        ref={frameRef}
        className="flowmatrix-overlay__frame"
        src="/netbrick/flowmatrix/?embed=1"
        title="FlowMatrix C 计算图"
        onLoad={() => {
          setReady(true);
          send();
        }}
      />
    </div>
  );
}
