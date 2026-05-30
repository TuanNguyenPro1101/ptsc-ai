import { useState, useRef, useEffect } from 'react';
import { ArrowUp, Loader2 } from 'lucide-react';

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
    // Reset height
    if (textRef.current) textRef.current.style.height = 'auto';
  };

  const canSend = Boolean(val.trim()) && !disabled;

  return (
    <div className="relative w-full">
      <label htmlFor="ptsc-chat-input" className="sr-only">
        Nhập câu hỏi phân tích dữ liệu
      </label>
      <textarea
        id="ptsc-chat-input"
        ref={textRef}
        rows={1}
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
        className="w-full min-h-[52px] bg-slate-50 border border-slate-200 rounded-xl py-3 pl-4 pr-12 text-sm focus:outline-none focus:border-cyan-400 resize-none disabled:opacity-60 transition-all placeholder:text-slate-400 leading-relaxed"
      />
      {/* Send button — inside textarea, bottom-right */}
      <button
        type="button"
        onClick={handleSend}
        disabled={!canSend}
        aria-label="Gửi câu hỏi"
        className={`absolute right-2.5 bottom-2.5 inline-flex items-center justify-center h-7 w-7 rounded-lg transition-all ${
          canSend
            ? 'bg-[var(--accent-navy)] text-white hover:bg-[#0e2d47] active:scale-90 shadow-sm'
            : 'bg-slate-200 text-slate-400 cursor-not-allowed'
        }`}
      >
        {disabled ? (
          <Loader2 className="w-3.5 h-3.5 animate-spin" />
        ) : (
          <ArrowUp className="w-3.5 h-3.5" />
        )}
      </button>
    </div>
  );

}
