"""Pure domain rules for freshness and five-minute sustained deviations."""
from datetime import timedelta
from uuid import NAMESPACE_URL, uuid5


def fresh(row):
    return abs((row['received_at']-row['measured_at']).total_seconds()) <= 60


def status(latest, last_fresh_received, now):
    if latest is None:
        return 'waiting'
    return 'online' if last_fresh_received and now-last_fresh_received < timedelta(minutes=5) else 'offline'


def alerts(rows, profile, activated_at):
    """Replay current activation in receipt order; old and duplicate times never advance timers."""
    states = {}
    result = []
    last_time = None
    for row in rows:
        when = row['measured_at']
        if not fresh(row) or when < activated_at or (last_time and when <= last_time):
            continue
        gap = last_time is not None and (when-last_time).total_seconds() > 60
        last_time = when
        for field, limits in profile['ranges'].items():
            value = row[field]
            outside = value < limits['min'] or value > limits['max']
            state = states.get(field)
            if not outside:
                if state and state.get('alert'):
                    state['alert']['resolved_at'] = when
                states.pop(field, None)
                continue
            if not state:
                state = {'since':when, 'alert':None}
                states[field] = state
            elif gap and not state['alert']:
                state['since'] = when
            if state['alert'] is None and (when-state['since']).total_seconds() >= 300:
                item = {'id':str(uuid5(NAMESPACE_URL, f"{profile['id']}:{activated_at}:{field}:{state['since']}")),
                    'profile_id':profile['id'], 'measurement':field, 'started_at':state['since'],
                    'triggered_at':when, 'observed_value':value, 'preferred_range':limits,
                    'resolved_at':None}
                state['alert'] = item
                result.append(item)
    return result
