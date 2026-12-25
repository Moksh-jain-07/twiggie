from collections import defaultdict, deque

SESSIONS = {}

def get(user_id):
    if user_id not in SESSIONS:
        SESSIONS[user_id] = {"history": deque(maxlen=10), "last_results": None, "cart": None, "pending": None}
    return SESSIONS[user_id]
