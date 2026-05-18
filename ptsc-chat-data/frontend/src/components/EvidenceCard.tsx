import { useState } from 'react';
import { ChevronDown, ChevronRight, ShieldCheck, AlertTriangle, Copy, Check, Database } from 'lucide-react';
import type { EvidencePackage } from '../types';

interface EvidenceCardProps {
  evidence: EvidencePackage;
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const handleCopy = () => {
    navigator.clipboard.writeText(text).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    });
  };
  return (
    <button
      onClick={handleCopy}
      className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-xs bg-gray-100 hover:bg-gray-200 text-gray-600 transition-colors"
      title="Sao chép token"
    >
      {copied ? <Check className="w-3 h-3 text-green-600" /> : <Copy className="w-3 h-3" />}
      {copied ? 'Đã sao chép' : 'Sao chép'}
    </button>
  );
}

export function EvidenceCard({ evidence }: EvidenceCardProps) {
  const [open, setOpen] = useState(false);

  const lowConfidence = evidence.confidence < 0.6;
  const hasLineage = Boolean(evidence.sql_lineage);
  const lineageIncomplete = !hasLineage && (!evidence.rag_chunks || evidence.rag_chunks.length === 0);

  return (
    <div className="mt-2 border border-gray-200 rounded-lg text-xs bg-white shadow-sm">
      {/* Header row */}
      <button
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center gap-2 px-3 py-2 text-left hover:bg-gray-50 transition-colors rounded-lg"
        aria-expanded={open}
      >
        {open ? (
          <ChevronDown className="w-3.5 h-3.5 text-gray-400 flex-shrink-0" />
        ) : (
          <ChevronRight className="w-3.5 h-3.5 text-gray-400 flex-shrink-0" />
        )}
        <ShieldCheck className="w-3.5 h-3.5 text-blue-500 flex-shrink-0" />
        <span className="font-medium text-gray-700">Nguồn dữ liệu</span>

        {/* Confidence badge */}
        <span
          className={`ml-auto px-1.5 py-0.5 rounded-full font-medium ${
            lowConfidence
              ? 'bg-amber-100 text-amber-700'
              : 'bg-green-100 text-green-700'
          }`}
        >
          {Math.round(evidence.confidence * 100)}%
        </span>

        {/* Lineage incomplete badge */}
        {lineageIncomplete && (
          <span className="px-1.5 py-0.5 rounded-full bg-gray-100 text-gray-500 font-medium">
            Lineage incomplete
          </span>
        )}
      </button>

      {/* Low confidence warning */}
      {lowConfidence && (
        <div className="mx-3 mb-2 flex items-start gap-1.5 bg-amber-50 border border-amber-200 rounded px-2 py-1.5 text-amber-700">
          <AlertTriangle className="w-3.5 h-3.5 flex-shrink-0 mt-0.5" />
          <span>Độ tin cậy thấp — vui lòng verify với dữ liệu gốc.</span>
        </div>
      )}

      {/* Expanded body */}
      {open && (
        <div className="px-3 pb-3 space-y-3 border-t border-gray-100 pt-2">

          {/* Tables / Sources */}
          {evidence.sources.length > 0 && (
            <div>
              <p className="font-medium text-gray-500 mb-1 flex items-center gap-1">
                <Database className="w-3 h-3" /> Bảng dữ liệu
              </p>
              <div className="flex flex-wrap gap-1">
                {evidence.sources.map((s) => (
                  <span
                    key={s.name}
                    className="px-2 py-0.5 bg-blue-50 text-blue-700 rounded-full border border-blue-100"
                  >
                    {s.name}
                  </span>
                ))}
              </div>
            </div>
          )}

          {/* SQL lineage */}
          {evidence.sql_lineage && (
            <div>
              <p className="font-medium text-gray-500 mb-1">SQL truy vấn</p>
              <pre className="bg-gray-50 border border-gray-200 rounded p-2 text-gray-700 overflow-x-auto whitespace-pre-wrap break-all leading-relaxed">
                {evidence.sql_lineage}
              </pre>
            </div>
          )}

          {/* RAG chunks */}
          {evidence.rag_chunks && evidence.rag_chunks.length > 0 && (
            <div>
              <p className="font-medium text-gray-500 mb-1">Tài liệu tham chiếu</p>
              <ul className="space-y-0.5">
                {evidence.rag_chunks.slice(0, 5).map((c, i) => (
                  <li key={i} className="flex items-center gap-2 text-gray-600">
                    <span className="w-4 text-right text-gray-400">{i + 1}.</span>
                    <span className="font-mono">{c.doc_id}</span>
                    <span className="text-gray-400">({Math.round(c.score * 100)}%)</span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Reproducibility token */}
          <div>
            <p className="font-medium text-gray-500 mb-1">Token tái lập</p>
            <div className="flex items-center gap-2">
              <code className="font-mono text-gray-600 truncate flex-1 bg-gray-50 border border-gray-200 rounded px-2 py-0.5">
                {evidence.reproducibility_token}
              </code>
              <CopyButton text={evidence.reproducibility_token} />
            </div>
          </div>

          {/* Policy / metadata footer */}
          <div className="flex flex-wrap gap-2 pt-1 border-t border-gray-100 text-gray-400">
            <span>Cache: <span className="text-gray-600">{evidence.policy_status.cache_layer}</span></span>
            {evidence.policy_status.pii_masked && (
              <span className="text-amber-600">PII masked</span>
            )}
            {evidence.policy_status.rbac_role && (
              <span>Role: <span className="text-gray-600">{evidence.policy_status.rbac_role}</span></span>
            )}
            <span className="ml-auto">{evidence.cache_key_version}</span>
          </div>
        </div>
      )}
    </div>
  );
}
