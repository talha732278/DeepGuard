import { useMemo, useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { X, ChevronLeft, ChevronRight } from 'lucide-react';
import { useDashboard } from '../context/DashboardContext';
import { badgeClass, detectionLabel, verdictLabel } from '../utils/dashboardHelpers';

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

const dateKey = (d) => {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
};

// A real month calendar of what was checked and when — grouped from the
// same upload history the History page already shows, not a new fetch.
const startOfDay = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate());

function ActivityCalendar({ onClose }) {
  const { history, stats } = useDashboard();
  const today = new Date();
  const todayStart = startOfDay(today);
  const accountCreatedStart = stats?.member_since ? startOfDay(new Date(stats.member_since)) : null;
  const [monthCursor, setMonthCursor] = useState(new Date(today.getFullYear(), today.getMonth(), 1));
  const [selectedDate, setSelectedDate] = useState(dateKey(today));

  const byDate = useMemo(() => {
    const map = {};
    for (const item of history) {
      const d = new Date(item.uploaded_at);
      const key = dateKey(d);
      if (!map[key]) map[key] = [];
      map[key].push(item);
    }
    for (const key in map) {
      map[key].sort((a, b) => new Date(b.uploaded_at) - new Date(a.uploaded_at));
    }
    return map;
  }, [history]);

  const year = monthCursor.getFullYear();
  const month = monthCursor.getMonth();
  const firstOfMonth = new Date(year, month, 1);
  const startOffset = firstOfMonth.getDay();
  const daysInMonth = new Date(year, month + 1, 0).getDate();

  const cells = [];
  for (let i = 0; i < startOffset; i++) cells.push(null);
  for (let day = 1; day <= daysInMonth; day++) cells.push(new Date(year, month, day));

  const monthLabel = monthCursor.toLocaleDateString(undefined, { month: 'long', year: 'numeric' });
  const selectedItems = selectedDate ? (byDate[selectedDate] || []) : [];
  const selectedLabel = selectedDate
    ? new Date(`${selectedDate}T00:00:00`).toLocaleDateString(undefined, {
        weekday: 'long', month: 'long', day: 'numeric', year: 'numeric',
      })
    : '';

  return (
    <AnimatePresence>
      <motion.div
        className="activity-calendar-overlay"
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        onClick={onClose}
      >
        <motion.div
          className="activity-calendar-modal"
          initial={{ opacity: 0, y: 16, scale: 0.97 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: 16, scale: 0.97 }}
          transition={{ duration: 0.18 }}
          onClick={(e) => e.stopPropagation()}
        >
          <div className="activity-calendar-topbar">
            <h3>Activity Calendar</h3>
            <button type="button" className="activity-calendar-close" onClick={onClose} aria-label="Close">
              <X size={18} />
            </button>
          </div>

          <div className="activity-calendar-body">
            <div className="activity-calendar-grid-wrap">
              <div className="activity-calendar-nav">
                <button
                  type="button"
                  onClick={() => setMonthCursor(new Date(year, month - 1, 1))}
                  aria-label="Previous month"
                >
                  <ChevronLeft size={16} />
                </button>
                <span>{monthLabel}</span>
                <button
                  type="button"
                  onClick={() => setMonthCursor(new Date(year, month + 1, 1))}
                  aria-label="Next month"
                >
                  <ChevronRight size={16} />
                </button>
              </div>

              <div className="activity-calendar-weekdays">
                {WEEKDAYS.map((w) => <span key={w}>{w}</span>)}
              </div>

              <div className="activity-calendar-days">
                {cells.map((d, i) => {
                  if (!d) return <span key={`empty-${i}`} className="activity-calendar-day empty" />;
                  const key = dateKey(d);
                  // Only dates from account creation through today are real
                  // activity days -- nothing could have happened before the
                  // account existed, and the future hasn't happened yet.
                  const inRange = d >= (accountCreatedStart || d) && d <= todayStart;
                  if (!inRange) {
                    return (
                      <span key={key} className="activity-calendar-day out-of-range">
                        <span className="activity-calendar-day-num">{d.getDate()}</span>
                      </span>
                    );
                  }
                  const items = byDate[key] || [];
                  const isToday = key === dateKey(today);
                  const isSelected = key === selectedDate;
                  return (
                    <button
                      type="button"
                      key={key}
                      className={`activity-calendar-day ${items.length ? 'has-activity' : ''} ${isToday ? 'today' : ''} ${isSelected ? 'selected' : ''}`}
                      onClick={() => setSelectedDate(key)}
                    >
                      <span className="activity-calendar-day-num">{d.getDate()}</span>
                      {items.length > 0 && <span className="activity-calendar-day-count">{items.length}</span>}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="activity-calendar-daylist">
              <div className="activity-calendar-daylist-header">{selectedLabel}</div>
              {selectedItems.length === 0 ? (
                <div className="empty-state activity-calendar-empty">No checks on this day.</div>
              ) : (
                <ul className="activity-calendar-items">
                  {selectedItems.map((item) => (
                    <li key={item.id} className="activity-calendar-item">
                      <span className="activity-calendar-item-time">
                        {new Date(item.uploaded_at).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}
                      </span>
                      <span className="activity-calendar-item-label">{detectionLabel(item)}</span>
                      <span className={`badge ${badgeClass(item.verdict)}`}>{verdictLabel(item.verdict, item.media_type)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        </motion.div>
      </motion.div>
    </AnimatePresence>
  );
}

export default ActivityCalendar;
