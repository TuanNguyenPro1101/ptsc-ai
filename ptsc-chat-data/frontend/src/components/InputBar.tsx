import { useState, useRef, useEffect } from 'react';
import { Loader2, Send } from 'lucide-react';

export function InputBar({ onSend, disabled, placeholder }: { onSend: (val: string) => void, disabled?: boolean, placeholder?: string }) {
  const [val, setVal] = useState('');
  const textRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (textRef.current) {
      textRef.current.style.height = 'auto';
      textRef.current.style.height = Math.min(textRef.current.scrollHeight, 140) + 'px';
    }
  }, [val]);

  const handleSend = () => {
    if (!val.trim() || disabled) return;
    onSend(val);
    setVal('');
  };

  return (
    <div className="relative flex items-center">
      <label htmlFor="ptsc-chat-input" className="sr-only">Nhập câu hỏi phân tích dữ liệu</label>
      <textarea
        id="ptsc-chat-input"
        ref={textRef}
        rows={2}
        value={val}
        onChange={e => setVal(e.target.value)}
        onKeyDown={e => {
          if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            handleSend();
          }
        }}
        placeholder={placeholder || 'Hỏi về doanh thu, chi phí, vận hành hoặc KPI...'}
        disabled={disabled}
        aria-label="Ô nhập câu hỏi phân tích dữ liệu"
        className="w-full min-h-[52px] bg-slate-50 border border-slate-200 rounded-lg py-3 pl-4 pr-12 text-sm focus:outline-none focus:ring-2 focus:ring-cyan-200 focus:border-cyan-400 resize-none disabled:opacity-60 transition-colors"
      />
      <button 
        type="button"
        onClick={handleSend}
        disabled={!val.trim() || disabled}
        aria-label="Gửi câu hỏi"
        className="absolute right-2 inline-flex items-center justify-center p-2 bg-[var(--accent-navy)] text-white rounded-md disabled:opacity-50 hover:bg-[#0e2d47] transition-colors"
      >
        {disabled ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
      </button>
    </div>
  );
}
