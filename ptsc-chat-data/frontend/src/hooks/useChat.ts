import { useState, useEffect } from 'react';
import { Message } from '../types';
import { askQuestion, getSuggestions } from '../api';

export function useChat() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [sessionId] = useState(() => {
    let id = localStorage.getItem('ptsc_session_id');
    if (!id || id.length < 8) {
      id = crypto.randomUUID().replace(/-/g, '').slice(0, 24);
      localStorage.setItem('ptsc_session_id', id);
    }
    return id;
  });

  useEffect(() => {
    getSuggestions().then(setSuggestions).catch(console.error);
  }, []);

  const getErrorMessage = (error: unknown): string => {
    if (error instanceof Error && error.message) {
      return error.message;
    }
    return 'Có lỗi xảy ra khi xử lý yêu cầu.';
  };

  const sendMessage = async (text: string) => {
    if (!text.trim()) return;

    const userMsg: Message = { id: Date.now().toString(), role: 'user', content: text };
    const assistMsgId = (Date.now() + 1).toString();
    const assistMsg: Message = { id: assistMsgId, role: 'assistant', content: '', isLoading: true, requestText: text };

    setMessages(prev => [...prev, userMsg, assistMsg]);

    try {
      const data = await askQuestion(text, sessionId);
      setMessages(prev => prev.map(m => 
        m.id === assistMsgId ? { ...m, isLoading: false, data, content: "Đã phân tích xong dữ liệu." } : m
      ));
    } catch (error: unknown) {
      setMessages(prev => prev.map(m => 
        m.id === assistMsgId ? { ...m, isLoading: false, error: getErrorMessage(error), content: "Có lỗi xảy ra khi xử lý yêu cầu." } : m
      ));
    }
  };

  const retryMessage = async (messageId: string) => {
    const target = messages.find(m => m.id === messageId && m.requestText);
    if (!target?.requestText) return;

    setMessages(prev => prev.map(m =>
      m.id === messageId
        ? { ...m, isLoading: true, error: undefined, data: undefined, content: '' }
        : m
    ));

    try {
      const data = await askQuestion(target.requestText, sessionId);
      setMessages(prev => prev.map(m =>
        m.id === messageId ? { ...m, isLoading: false, data, content: 'Đã phân tích xong dữ liệu.' } : m
      ));
    } catch (error: unknown) {
      setMessages(prev => prev.map(m =>
        m.id === messageId
          ? { ...m, isLoading: false, error: getErrorMessage(error), content: 'Có lỗi xảy ra khi xử lý yêu cầu.' }
          : m
      ));
    }
  };

  return { messages, suggestions, sendMessage, retryMessage };
}
