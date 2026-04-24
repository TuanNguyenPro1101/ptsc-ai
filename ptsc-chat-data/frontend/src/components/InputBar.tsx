import { useState, useRef, useEffect } from 'react';
import { Send } from 'lucide-react';

export function InputBar({ onSend, disabled }: { onSend: (val: string) => void, disabled?: boolean }) {
  const [val, setVal] = useState('');
  const textRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    if (textRef.current) {
      textRef.current.style.height = 'auto';
      textRef.current.style.height = Math.min(textRef.current.scrollHeight, 120) + 'px';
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
        rows={1}
        value={val}
        onChange={e => setVal(e.target.value)}
        onKeyDown={e => {
          if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            handleSend();
          }
        }}
        placeholder="Hỏi về dự án, hợp đồng hoặc KPI..."
        disabled={disabled}
        aria-label="Ô nhập câu hỏi phân tích dữ liệu"
        className="w-full bg-slate-50 border border-slate-200 rounded-lg py-2.5 px-4 text-sm focus:outline-none focus:ring-1 focus:ring-indigo-500 resize-none disabled:opacity-50 transition-colors"
      />
      <button 
        type="button"
        onClick={handleSend}
        disabled={!val.trim() || disabled}
        aria-label="Gửi câu hỏi"
        className="absolute right-2 p-1.5 bg-[#1E3A5F] text-white rounded-md disabled:opacity-50 hover:bg-[#142A45] transition-colors"
      >
        <Send className="w-4 h-4" />
      </button>
    </div>
  );
}
