import { useState } from 'react';
import { Building2, Clock, Shield, Users, X } from 'lucide-react';
import { acceptPendingInvite, clearWorkspaceIdentity, declinePendingInvite } from '../api';
import type { PendingInviteDetail } from '../types';

interface InviteAcceptModalProps {
  invite: PendingInviteDetail;
  onAccepted: () => void;
  onDeclined: () => void;
  onClose: () => void;
}

function roleLabel(role: string): string {
  const normalized = String(role || '').trim().toLowerCase();
  if (normalized === 'admin') return 'Quản trị viên';
  if (normalized === 'analyst') return 'Phân tích viên';
  if (normalized === 'viewer') return 'Người xem';
  if (normalized === 'trial') return 'Trial admin';
  return role || 'Thành viên';
}

function industryLabel(industry: string): string {
  const normalized = String(industry || '').trim();
  if (normalized === 'heavy_industry') return 'Công nghiệp nặng';
  if (normalized === 'commerce_logistics') return 'Thương mại & Logistics';
  if (normalized === 'real_estate_services') return 'Bất động sản & Dịch vụ';
  if (normalized === 'mechanical_manufacturing') return 'Cơ khí chế tạo';
  return normalized || 'Chưa xác định';
}

function timeRemaining(expiresAt: string): string {
  const timestamp = Date.parse(expiresAt);
  if (!Number.isFinite(timestamp)) return '';
  const diffMs = timestamp - Date.now();
  if (diffMs <= 0) return 'Đã hết hạn';
  const days = Math.floor(diffMs / 86_400_000);
  const hours = Math.floor((diffMs % 86_400_000) / 3_600_000);
  if (days > 0) return `Còn ${days} ngày ${hours} giờ`;
  return `Còn ${Math.max(hours, 1)} giờ`;
}

export function InviteAcceptModal({ invite, onAccepted, onDeclined, onClose }: InviteAcceptModalProps) {
  const [loadingAction, setLoadingAction] = useState<'accept' | 'decline' | ''>('');
  const [error, setError] = useState('');
  const confirmedMembers = invite.members.filter((member) => member.user_email);
  const admins = confirmedMembers.filter((member) => ['admin', 'owner', 'trial'].includes(String(member.role).toLowerCase()));
  const others = confirmedMembers.filter((member) => !['admin', 'owner', 'trial'].includes(String(member.role).toLowerCase()));

  const handleAccept = async () => {
    setError('');
    setLoadingAction('accept');
    try {
      await acceptPendingInvite(invite.org_id);
      clearWorkspaceIdentity();
      onAccepted();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không thể chấp nhận lời mời.');
    } finally {
      setLoadingAction('');
    }
  };

  const handleDecline = async () => {
    setError('');
    setLoadingAction('decline');
    try {
      await declinePendingInvite(invite.org_id);
      onDeclined();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không thể từ chối lời mời.');
    } finally {
      setLoadingAction('');
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4" role="dialog" aria-modal="true" aria-labelledby="pending-invite-title">
      <div className="w-full max-w-md overflow-hidden rounded-lg border border-line-soft bg-paper shadow-xl">
        <div className="flex items-center justify-between border-b border-line-soft px-5 py-4">
          <div>
            <h2 id="pending-invite-title" className="text-base font-bold text-ink">Lời mời tham gia workspace</h2>
            <p className="mt-0.5 text-xs text-ink-soft">Bạn đang có một lời mời từ tổ chức khác.</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex h-8 w-8 items-center justify-center rounded-md text-ink-soft transition-colors hover:bg-paper-soft hover:text-ink"
            aria-label="Đóng"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="space-y-4 px-5 py-4">
          <div className="rounded-lg border border-line-soft bg-paper-soft p-3">
            <div className="flex items-center gap-3">
              <div className="flex h-10 w-10 items-center justify-center rounded-md bg-cyan-soft text-rail">
                <Building2 className="h-5 w-5" />
              </div>
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold text-ink">{invite.org_name || invite.org_id}</p>
                <p className="text-xs text-ink-soft">{industryLabel(invite.industry)}</p>
              </div>
            </div>
          </div>

          <div className="grid gap-2 text-sm text-ink-soft">
            <div className="flex items-center gap-2">
              <Shield className="h-4 w-4" />
              <span>Vai trò: <strong className="font-semibold text-ink">{roleLabel(invite.role_offered)}</strong></span>
            </div>
            {invite.invited_by && (
              <div className="flex items-center gap-2">
                <Users className="h-4 w-4" />
                <span>Mời bởi: <strong className="font-semibold text-ink">{invite.invited_by}</strong></span>
              </div>
            )}
            {invite.expires_at && (
              <div className="flex items-center gap-2">
                <Clock className="h-4 w-4" />
                <span>{timeRemaining(invite.expires_at)}</span>
              </div>
            )}
          </div>

          {confirmedMembers.length > 0 && (
            <div className="space-y-2">
              <p className="text-xs font-semibold uppercase tracking-wide text-ink-soft">Thành viên hiện tại</p>
              <div className="max-h-32 overflow-y-auto rounded-md border border-line-soft bg-paper px-3 py-2">
                {[...admins, ...others].slice(0, 8).map((member, index) => (
                  <div key={`${member.user_email}-${index}`} className="flex items-center justify-between gap-3 py-1 text-xs">
                    <span className="truncate text-ink">{member.user_email}</span>
                    <span className="shrink-0 rounded bg-paper-soft px-1.5 py-0.5 font-medium text-ink-soft">{roleLabel(member.role)}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">
            Nếu chấp nhận, bạn sẽ rời workspace trial hiện tại và chuyển sang workspace này.
          </div>

          {error && <p className="text-sm font-medium text-red-600">{error}</p>}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-line-soft px-5 py-4">
          <button
            type="button"
            onClick={handleDecline}
            disabled={Boolean(loadingAction)}
            className="rounded-md border border-line-soft bg-paper px-3 py-2 text-sm font-semibold text-ink-soft transition-colors hover:bg-paper-soft disabled:opacity-50"
          >
            {loadingAction === 'decline' ? 'Đang xử lý...' : 'Từ chối'}
          </button>
          <button
            type="button"
            onClick={handleAccept}
            disabled={Boolean(loadingAction)}
            className="rounded-md bg-rail px-3 py-2 text-sm font-semibold text-white transition-colors hover:bg-[#17466f] disabled:opacity-50"
          >
            {loadingAction === 'accept' ? 'Đang xử lý...' : 'Chấp nhận'}
          </button>
        </div>
      </div>
    </div>
  );
}
