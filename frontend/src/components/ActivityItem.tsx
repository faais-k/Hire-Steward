import type { ActivityEvent } from '../types';

const activityDate = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' });

export function ActivityItem({ event, showDetail = false }: { event: ActivityEvent; showDetail?: boolean }) {
  const timestamp = event.timestamp ? new Date(event.timestamp) : null;
  const validTime = timestamp && Number.isFinite(timestamp.getTime()) ? timestamp : null;

  return (
    <li className="ledger-activity-item">
      <div className="ledger-activity-copy">
        <strong>{event.title}</strong>
        {showDetail && event.detail && <p>{event.detail}</p>}
      </div>
      {validTime ? <time dateTime={validTime.toISOString()}>{activityDate.format(validTime)}</time>
        : <span>Time unavailable</span>}
    </li>
  );
}
