import { lazy, Suspense } from 'react';
import { useChat } from './hooks/useChat';
import { ChatPanel } from './components/ChatPanel';

const ResultPanel = lazy(async () => {
  const mod = await import('./components/ResultPanel');
  return { default: mod.ResultPanel };
});

export default function App() {
  const { messages, suggestions, sendMessage, retryMessage, clearHistory } = useChat();
  
  const latestData = [...messages].reverse().find(m => m.role === 'assistant' && m.data)?.data;

  return (
    <div className="app-shell flex w-full h-screen bg-[#F1F3F5] text-slate-800 font-sans overflow-hidden print:h-auto print:overflow-visible print:bg-white">
      <aside className="w-[389px] flex-none h-full bg-white border-r border-slate-200 flex flex-col shadow-sm z-10 print:hidden">
        <ChatPanel 
          messages={messages} 
          suggestions={suggestions} 
          onSendMessage={sendMessage}
          onRetryMessage={retryMessage}
          onClearHistory={clearHistory}
        />
      </aside>

      <main className="result-main flex-1 flex flex-col h-full bg-[#F1F3F5] overflow-hidden relative print:h-auto print:overflow-visible print:bg-white">
        {latestData ? (
          <Suspense fallback={<div className="p-6 text-sm text-slate-500">Đang tải bảng kết quả...</div>}>
            <ResultPanel data={latestData} />
          </Suspense>
        ) : (
          <div className="flex-1 flex items-center justify-center p-8">
            <div className="text-center max-w-md">
              <div className="mx-auto h-16 w-16 bg-indigo-50 text-indigo-600 rounded-2xl flex items-center justify-center mb-6 border border-indigo-100 shadow-sm">
                <svg className="h-8 w-8" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M9 19v-6a2 2 0 00-2-2H5a2 2 0 00-2 2v6a2 2 0 002 2h2a2 2 0 002-2zm0 0V9a2 2 0 012-2h2a2 2 0 012 2v10m-6 0a2 2 0 002 2h2a2 2 0 002-2m0 0V5a2 2 0 012-2h2a2 2 0 012 2v14a2 2 0 01-2 2h-2a2 2 0 01-2-2z" />
                </svg>
              </div>
              <h3 className="text-lg font-semibold text-slate-800">ORCA — Operational Real-time Chat Analytics</h3>
              <p className="mt-2 text-sm text-slate-500 leading-relaxed">
                Hệ thống ORCA cho phân tích vận hành thời gian thực. Hãy nhập yêu cầu vào khung chat bên trái để truy xuất dữ liệu, insights và biểu đồ trực quan.
              </p>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
