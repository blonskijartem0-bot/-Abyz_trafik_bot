import sqlite3
from pathlib import Path
from decimal import Decimal

class Database:
    def __init__(self, path):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.con() as c:
            c.executescript('''
            CREATE TABLE IF NOT EXISTS users(user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, last_name TEXT, referrer_id INTEGER, display_username TEXT, real_name TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS referrals(id INTEGER PRIMARY KEY AUTOINCREMENT, referrer_id INTEGER, referred_id INTEGER UNIQUE, reward TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS invites(user_id INTEGER, channel_key TEXT, invite_url TEXT, PRIMARY KEY(user_id,channel_key));
            CREATE TABLE IF NOT EXISTS invite_joins(channel_key TEXT, invite_url TEXT, joined_user_id INTEGER, referrer_id INTEGER, created_at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(channel_key,joined_user_id));
            CREATE TABLE IF NOT EXISTS claims(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, channel_key TEXT, reward TEXT, status TEXT DEFAULT 'pending', created_at TEXT DEFAULT CURRENT_TIMESTAMP, reviewed_at TEXT, UNIQUE(user_id,channel_key));
            CREATE TABLE IF NOT EXISTS ledger(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, amount TEXT, kind TEXT, reference TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS payouts(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, amount TEXT, method TEXT, details TEXT, status TEXT DEFAULT 'pending', created_at TEXT DEFAULT CURRENT_TIMESTAMP, reviewed_at TEXT);
            ''')
            cols={r['name'] for r in c.execute('PRAGMA table_info(users)')}
            if 'display_username' not in cols: c.execute('ALTER TABLE users ADD COLUMN display_username TEXT')
            if 'real_name' not in cols: c.execute('ALTER TABLE users ADD COLUMN real_name TEXT')

    def con(self):
        c=sqlite3.connect(self.path, timeout=30); c.row_factory=sqlite3.Row
        c.execute('PRAGMA foreign_keys=ON'); c.execute('PRAGMA journal_mode=WAL'); return c

    def register_user(self, uid, username, first, last, ref=None):
        with self.con() as c:
            if c.execute('SELECT 1 FROM users WHERE user_id=?',(uid,)).fetchone():
                c.execute('UPDATE users SET username=?,first_name=?,last_name=? WHERE user_id=?',(username,first,last,uid)); return False
            if ref and (ref==uid or not c.execute('SELECT 1 FROM users WHERE user_id=?',(ref,)).fetchone()): ref=None
            c.execute('INSERT INTO users(user_id,username,first_name,last_name,referrer_id) VALUES(?,?,?,?,?)',(uid,username,first,last,ref)); return True

    def set_display_username(self, uid, value):
        with self.con() as c:
            c.execute('UPDATE users SET display_username=? WHERE user_id=?',(value,uid))
            c.execute('DELETE FROM invites WHERE user_id=?',(uid,))

    def set_real_name(self, uid, value):
        with self.con() as c:
            c.execute('UPDATE users SET real_name=? WHERE user_id=?',(value,uid))
            c.execute('DELETE FROM invites WHERE user_id=?',(uid,))

    def approved_claims(self, uid):
        with self.con() as c:
            return {r['channel_key'] for r in c.execute("SELECT channel_key FROM claims WHERE user_id=? AND status='approved'",(uid,))}

    def add_referral(self, ref, uid, reward):
        if not ref or ref==uid: return False
        with self.con() as c:
            cur=c.execute('INSERT OR IGNORE INTO referrals(referrer_id,referred_id,reward) VALUES(?,?,?)',(ref,uid,str(reward)))
            if cur.rowcount: c.execute('INSERT INTO ledger(user_id,amount,kind,reference) VALUES(?,?,?,?)',(ref,str(reward),'referral',str(uid)))
            return bool(cur.rowcount)

    def user(self, uid):
        with self.con() as c:
            r=c.execute('SELECT * FROM users WHERE user_id=?',(uid,)).fetchone(); return dict(r) if r else None
    def get_invite(self, uid, key):
        with self.con() as c:
            r=c.execute('SELECT invite_url FROM invites WHERE user_id=? AND channel_key=?',(uid,key)).fetchone(); return r['invite_url'] if r else None
    def save_invite(self, uid, key, url):
        with self.con() as c: c.execute('INSERT OR REPLACE INTO invites VALUES(?,?,?)',(uid,key,url))
    def referrer_for_invite(self, url, key):
        with self.con() as c:
            r=c.execute('SELECT user_id FROM invites WHERE invite_url=? AND channel_key=?',(url,key)).fetchone(); return r['user_id'] if r else None
    def record_invite_join(self,key,url,joined,ref,reward):
        if not ref or ref==joined: return False
        with self.con() as c:
            cur=c.execute('INSERT OR IGNORE INTO invite_joins VALUES(?,?,?, ?,CURRENT_TIMESTAMP)',(key,url,joined,ref))
            if cur.rowcount:
                referral=c.execute('INSERT OR IGNORE INTO referrals(referrer_id,referred_id,reward) VALUES(?,?,?)',(ref,joined,str(reward)))
                if referral.rowcount:
                    c.execute('INSERT INTO ledger(user_id,amount,kind,reference) VALUES(?,?,?,?)',(ref,str(reward),'channel_invite',f'{key}:{joined}'))
            return bool(cur.rowcount)
    def invite_join_history(self, limit=100):
        with self.con() as c:
            rows=c.execute('''SELECT j.channel_key,j.invite_url,j.joined_user_id,j.referrer_id,j.created_at, u.username AS joined_tg_username,u.display_username AS joined_name,u.real_name AS joined_real_name,r.username AS referrer_tg_username,r.display_username AS referrer_name,r.real_name AS referrer_real_name FROM invite_joins j LEFT JOIN users u ON u.user_id=j.joined_user_id LEFT JOIN users r ON r.user_id=j.referrer_id ORDER BY j.created_at DESC LIMIT ?''',(limit,)).fetchall()
            return [dict(x) for x in rows]

    def claim(self,uid,key,reward):
        with self.con() as c:
            r=c.execute('SELECT id,status FROM claims WHERE user_id=? AND channel_key=?',(uid,key)).fetchone()
            if r:
                if r['status']=='rejected':
                    c.execute("UPDATE claims SET reward=?,status='pending',created_at=CURRENT_TIMESTAMP,reviewed_at=NULL WHERE id=?",(str(reward),r['id'])); return 'pending'
                return r['status']
            c.execute('INSERT INTO claims(user_id,channel_key,reward) VALUES(?,?,?)',(uid,key,str(reward))); return 'pending'
    def review_claim(self,uid,key,status):
        with self.con() as c:
            r=c.execute("SELECT id,reward FROM claims WHERE user_id=? AND channel_key=? AND status='pending'",(uid,key)).fetchone()
            if not r: return False
            c.execute('UPDATE claims SET status=?,reviewed_at=CURRENT_TIMESTAMP WHERE id=?',(status,r['id']))
            if status=='approved': c.execute('INSERT INTO ledger(user_id,amount,kind,reference) VALUES(?,?,?,?)',(uid,r['reward'],'subscription',str(r['id'])))
            return True
    def stats(self,uid):
        with self.con() as c:
            credits=sum((Decimal(x['amount']) for x in c.execute('SELECT amount FROM ledger WHERE user_id=?',(uid,))),Decimal('0'))
            reserved=sum((Decimal(x['amount']) for x in c.execute("SELECT amount FROM payouts WHERE user_id=? AND status IN ('pending','paid')",(uid,))),Decimal('0'))
            pending=sum((Decimal(x['reward']) for x in c.execute("SELECT reward FROM claims WHERE user_id=? AND status='pending'",(uid,))),Decimal('0'))
            refs=c.execute('SELECT COUNT(*) v FROM referrals WHERE referrer_id=?',(uid,)).fetchone()['v']
            return {'available':max(Decimal('0'),credits-reserved),'pending':pending,'earned':credits,'referrals':refs}
    def new_payout(self,uid,amount,method,details):
        with self.con() as c:
            c.execute('BEGIN IMMEDIATE')
            credits=sum((Decimal(x['amount']) for x in c.execute('SELECT amount FROM ledger WHERE user_id=?',(uid,))),Decimal('0'))
            reserved=sum((Decimal(x['amount']) for x in c.execute("SELECT amount FROM payouts WHERE user_id=? AND status IN ('pending','paid')",(uid,))),Decimal('0'))
            amt=Decimal(str(amount))
            if amt<=0 or amt>credits-reserved: raise ValueError('Insufficient balance')
            cur=c.execute('INSERT INTO payouts(user_id,amount,method,details) VALUES(?,?,?,?)',(uid,str(amt),method,details)); return cur.lastrowid
    def review_payout(self,pid,status):
        with self.con() as c:
            r=c.execute("SELECT * FROM payouts WHERE id=? AND status='pending'",(pid,)).fetchone()
            if not r: return None
            c.execute('UPDATE payouts SET status=?,reviewed_at=CURRENT_TIMESTAMP WHERE id=?',(status,pid)); return dict(r)
    def global_stats(self):
        with self.con() as c: return {'users':c.execute('SELECT COUNT(*) v FROM users').fetchone()['v'],'claims':c.execute("SELECT COUNT(*) v FROM claims WHERE status='pending'").fetchone()['v'],'payouts':c.execute("SELECT COUNT(*) v FROM payouts WHERE status='pending'").fetchone()['v']}
    def users(self):
        with self.con() as c: return [dict(x) for x in c.execute('SELECT user_id,username,display_username FROM users ORDER BY created_at DESC LIMIT 50')]
    def admin_user_detail(self, uid):
        with self.con() as c:
            u=c.execute('SELECT * FROM users WHERE user_id=?',(uid,)).fetchone()
            if not u: return None
            claims=[dict(x) for x in c.execute('SELECT channel_key,reward,status,created_at,reviewed_at FROM claims WHERE user_id=? ORDER BY created_at DESC',(uid,))]
            refs=c.execute('SELECT COUNT(*) v FROM referrals WHERE referrer_id=?',(uid,)).fetchone()['v']
            return {'user':dict(u),'stats':self.stats(uid),'claims':claims,'referrals':refs}

    def pending_claims(self):
        with self.con() as c: return [dict(x) for x in c.execute("SELECT * FROM claims WHERE status='pending' ORDER BY created_at LIMIT 50")]
    def pending_payouts(self):
        with self.con() as c: return [dict(x) for x in c.execute("SELECT * FROM payouts WHERE status='pending' ORDER BY created_at LIMIT 50")]
