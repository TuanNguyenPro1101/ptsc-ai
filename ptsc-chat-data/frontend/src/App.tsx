import { lazy, Suspense } from 'react';
import { useChat } from './hooks/useChat';
import { ChatPanel } from './components/ChatPanel';
import { Activity, Database, Gauge, Sparkles } from 'lucide-react';

const ResultPanel = lazy(async () => {
  const mod = await import('./components/ResultPanel');
  return { default: mod.ResultPanel };
});

export default function App() {
  const {
    messages,
    suggestions,
    sendMessage,
    retryMessage,
    clarifyMessage,
    sessionTitle,
    sessions,
    currentSessionId,
    newChat,
    loadSession,
    renameCurrentSession,
    renameSession,
    deleteSession,
  } = useChat();

  const latestData = [...messages].reverse().find(m => m.role === 'assistant' && m.data)?.data;

  return (
    <div className="app-shell flex w-full h-screen bg-[var(--bg-canvas)] text-[var(--text-primary)] font-sans overflow-hidden print:h-auto print:overflow-visible print:bg-white flex-col">
      <div className="flex-1 flex overflow-hidden lg:flex-row flex-col">
        <aside className="lg:w-[400px] lg:min-w-[380px] lg:max-w-[420px] w-full lg:h-full h-[48vh] bg-white border-r border-slate-200 border-b lg:border-b-0 flex flex-col shadow-sm z-10 print:hidden">
          <ChatPanel
            messages={messages}
            suggestions={suggestions}
            onSendMessage={sendMessage}
            onRetryMessage={retryMessage}
            onClarifyMessage={clarifyMessage}
            sessionTitle={sessionTitle}
            sessions={sessions}
            currentSessionId={currentSessionId}
            onRenameCurrentSession={renameCurrentSession}
            onLoadSession={loadSession}
            onRenameSession={renameSession}
            onDeleteSession={deleteSession}
            onNewChat={newChat}
          />
        </aside>

        <main className="result-main flex-1 flex flex-col h-full bg-[var(--bg-canvas)] overflow-hidden relative print:h-auto print:overflow-visible print:bg-white">
          {latestData ? (
            <Suspense fallback={<div className="p-6 text-sm text-slate-500">Đang tải bảng kết quả...</div>}>
              <ResultPanel data={latestData} />
            </Suspense>
          ) : (
            <div className="flex-1 flex items-center justify-center p-8">
              <div className="text-center max-w-2xl w-full orca-card p-8">
                <div className="mx-auto h-16 w-16 bg-cyan-50 text-cyan-700 rounded-xl flex items-center justify-center mb-5 border border-cyan-100">
                  <Gauge className="h-8 w-8" />
                </div>
                <h3 className="text-lg font-bold text-slate-900">ORCA Intelligence | Analytics & Insights</h3>
                <p className="mt-2 text-sm text-slate-600 leading-relaxed">
                  Chọn một truy vấn mẫu hoặc đặt câu hỏi tự nhiên để bắt đầu phân tích dữ liệu, kiểm tra SQL và theo dõi logs vận hành.
                </p>
                <div className="mt-6 grid grid-cols-1 md:grid-cols-3 gap-3 text-left">
                  {[
                    { icon: <Database className="h-4 w-4" />, label: 'Hiệu quả dự án', text: 'Top 5 dự án có lợi nhuận cao nhất trong năm nay?' },
                    { icon: <Activity className="h-4 w-4" />, label: 'Biến động chi phí', text: 'Dự án nào có chi phí tăng đột biến trong 12 tháng gần nhất?' },
                    { icon: <Sparkles className="h-4 w-4" />, label: 'Rủi ro tiến độ', text: 'Dự án nào đang trễ tiến độ và có billing thấp nhất so với kế hoạch?' },
                  ].map((item, idx) => (
                    <button
                      key={idx}
                      type="button"
                      onClick={() => sendMessage(item.text)}
                      className="rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700 hover:border-cyan-300 hover:bg-cyan-50 transition-colors"
                    >
                      <span className="inline-flex items-center gap-2 font-semibold text-slate-800 mb-1">{item.icon} {item.label}</span>
                      <span className="block text-xs leading-relaxed text-slate-600">{item.text}</span>
                    </button>
                  ))}
                </div>
              </div>
            </div>
          )}
        </main>
      </div>
      <footer className="flex-none border-t border-slate-200 bg-white py-1 text-center text-[11px] font-medium text-slate-500 print:hidden">
        ORCA Intelligence | Analytics & Insights © 2026
      </footer>
    </div>
  );
}
