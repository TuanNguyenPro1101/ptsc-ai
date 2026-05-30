import { useState, useRef, useEffect } from 'react';
import { Loader2, Send } from 'lucide-react';

export function InputBar({
  onSend,
  disabled,
  placeholder,
}: {
  onSend: (val: string) => void;
  disabled?: boolean;
  placeholder?: string;
}) {
  const [val, setVal] = useState('');
  const textRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (textRef.current) {
      textRef.current.style.height = 'auto';
      textRef.current.style.height =
        Math.min(textRef.current.scrollHeight, 140) + 'px';
    }
  }, [val]);

  const handleSend = () => {
    if (!val.trim() || disabled) return;
    onSend(val);
    setVal('');
  };

  const canSend = Boolean(val.trim()) && !disabled;

  return (
    <div className="relative flex items-end gap-2">
      <label htmlFor="ptsc-chat-input" className="sr-only">
        Nhập câu hỏi phân tích dữ liệu
      </label>
      <textarea
        id="ptsc-chat-input"
        ref={textRef}
        rows={2}
        value={val}
        onChange={(e) => setVal(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            handleSend();
          }
        }}
        placeholder={
          placeholder || 'Hỏi về doanh thu, chi phí, vận hành hoặc KPI...'
        }
        disabled={disabled}
        aria-label="Ô nhập câu hỏi phân tích dữ liệu"
        className="flex-1 min-h-[48px] bg-slate-50 border border-slate-200 rounded-xl py-3 pl-4 pr-4 text-sm focus:outline-none focus:ring-2 focus:ring-cyan-200 focus:border-cyan-400 resize-none disabled:opacity-60 transition-all placeholder:text-slate-400"
      />
      <button
        type="button"
        onClick={handleSend}
        disabled={!canSend}
        aria-label="Gửi câu hỏi"
        className={`flex-none mb-0.5 inline-flex items-center justify-center h-10 w-10 rounded-xl transition-all ${
          canSend
            ? 'bg-[var(--accent-navy)] text-white hover:bg-[#0e2d47] active:scale-95 shadow-sm hover:shadow-md'
            : 'bg-slate-100 text-slate-400 cursor-not-allowed'
        }`}
      >
        {disabled ? (
          <Loader2 className="w-4 h-4 animate-spin" />
        ) : (
          <Send className="w-4 h-4" />
        )}
      </button>
    </div>
  );
}
