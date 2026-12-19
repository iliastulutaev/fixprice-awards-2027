import os, sqlite3, secrets, time, json, hmac, hashlib, base64, io, csv, re
from pathlib import Path
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlsplit
from wsgiref.simple_server import make_server, WSGIServer, WSGIRequestHandler
from socketserver import ThreadingMixIn
ROOT=Path(__file__).resolve().parent
DATA=Path(os.environ.get('DATA_DIR',str(ROOT/'data'))); DATA.mkdir(parents=True,exist_ok=True)
def persistent(name, generator):
    p=DATA/name
    if not p.exists():
        try:
            with p.open('x') as f: f.write(generator())
        except FileExistsError: pass
    return p.read_text().strip()
PASSWORD=os.environ.get('ADMIN_PASSWORD') or persistent('admin_password.txt',lambda: secrets.token_urlsafe(12))
SECRET=persistent('session_secret.txt',lambda: secrets.token_hex(32)).encode()
if not os.environ.get('ADMIN_PASSWORD'): print('Пароль администратора:',PASSWORD,flush=True)
NAMES=['Лучший фильм','Лучший актёр','Лучшая актриса','Лучшая роль второго плана','Приз зрительских симпатий']
PHOTOS=DATA/"photos"; PHOTOS.mkdir(exist_ok=True)
DB=DATA/'awards.sqlite3'
def db():
    c=sqlite3.connect(DB,timeout=15);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');return c
with db() as c:
    c.executescript('''PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS nominations(id INTEGER PRIMARY KEY,title TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'ready');
    CREATE TABLE IF NOT EXISTS candidates(id INTEGER PRIMARY KEY AUTOINCREMENT,nomination INTEGER NOT NULL REFERENCES nominations(id),name TEXT NOT NULL,subtitle TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS votes(nomination INTEGER NOT NULL REFERENCES nominations(id),candidate INTEGER NOT NULL REFERENCES candidates(id),voter TEXT NOT NULL,created INTEGER NOT NULL,PRIMARY KEY(nomination,voter));
    CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
    INSERT OR IGNORE INTO settings VALUES('active','0');
    ''')
    if 'photo' not in [r[1] for r in c.execute('PRAGMA table_info(candidates)')]: c.execute("ALTER TABLE candidates ADD COLUMN photo TEXT NOT NULL DEFAULT ''")
    c.executemany('INSERT OR IGNORE INTO nominations(id,title) VALUES(?,?)',enumerate(NAMES,1))
def sign(s):return hmac.new(SECRET,s.encode(),hashlib.sha256).hexdigest()
def cookie_value(env,name):
    try:
        ck=SimpleCookie();ck.load(env.get('HTTP_COOKIE',''));return ck[name].value if name in ck else ''
    except Exception:return ''
def secure(env):return env.get('wsgi.url_scheme')=='https' or env.get('HTTP_X_FORWARDED_PROTO','').split(',')[0].strip()=='https'
def cookie(env,name,val,maxage):return ('Set-Cookie',f'{name}={val}; Path=/; HttpOnly; SameSite=Strict; Max-Age={maxage}'+('; Secure' if secure(env) else ''))
def admin(env):
    raw=cookie_value(env,'aw_admin')
    try:
        stamp,nonce,sig=raw.split('.'); return int(stamp)>time.time() and hmac.compare_digest(sign(stamp+'.'+nonce),sig)
    except Exception:return False
def voter(env):
    v=cookie_value(env,'aw_voter')
    if re.fullmatch(r'[a-f0-9]{48}',v): return v,[]
    v=secrets.token_hex(24);return v,[cookie(env,'aw_voter',v,60*60*24*90)]
def response(start,data,status='200 OK',ctype='application/json; charset=utf-8',headers=()):
    if isinstance(data,(dict,list)):data=json.dumps(data,ensure_ascii=False).encode()
    elif isinstance(data,str):data=data.encode()
    start(status,[('Content-Type',ctype),('Content-Length',str(len(data))),('Cache-Control','no-store'),('X-Content-Type-Options','nosniff'),*headers]);return [data]
def current(c):return int(c.execute("SELECT value FROM settings WHERE key='active'").fetchone()[0])
def active(c,n):c.execute("UPDATE settings SET value=? WHERE key='active'",(str(n),))
def candidate_rows(c,n):return [dict(r) for r in c.execute('SELECT id,name,subtitle,photo FROM candidates WHERE nomination=? ORDER BY id',(n,))]
def admin_state(c):
    arr=[]
    for row in c.execute('SELECT * FROM nominations ORDER BY id'):
        x=dict(row); x['candidates']=[dict(r) for r in c.execute('SELECT c.id,c.name,c.subtitle,c.photo,COUNT(v.candidate) AS votes FROM candidates c LEFT JOIN votes v ON v.candidate=c.id WHERE c.nomination=? GROUP BY c.id ORDER BY c.id',(row['id'],))];x['total']=sum(v['votes'] for v in x['candidates']);arr.append(x)
    return {'active':current(c),'nominations':arr}
def public_state(c,v):
    n=current(c)
    if not n:return {'active':None}
    r=c.execute('SELECT * FROM nominations WHERE id=?',(n,)).fetchone(); x=dict(r);x['candidates']=candidate_rows(c,n); x['voted']=None
    vote=c.execute('SELECT candidate FROM votes WHERE nomination=? AND voter=?',(n,v)).fetchone()
    if vote:x['voted']=vote[0]
    return {'active':x}
class Bad(Exception):pass
def require(condition,message):
    if not condition:raise Bad(message)
def body(env):
    require(env.get('CONTENT_TYPE','').split(';')[0]=='application/json','Неверный формат запроса')
    size=int(env.get('CONTENT_LENGTH') or 0);require(0<size<8500000,'Неверный размер запроса');return json.loads(env['wsgi.input'].read(size))
def save_photo(value):
    if not value:return ''
    require(isinstance(value,str) and value.startswith('data:image/'),'Неверный формат фотографии')
    try:
        from PIL import Image, ImageOps
        raw=base64.b64decode(value.split(',',1)[1],validate=True)
        require(len(raw)<=6000000,'Фото слишком большое')
        im=Image.open(io.BytesIO(raw));require(im.width*im.height<=40000000,'Фото слишком большое')
        im=ImageOps.exif_transpose(im).convert('RGB');im.thumbnail((1000,1000));b=io.BytesIO();im.save(b,'JPEG',quality=88,optimize=True);raw=b.getvalue()
        name=hashlib.sha256(raw).hexdigest()+'.jpg';(PHOTOS/name).write_bytes(raw);return '/photos/'+name
    except Bad:raise
    except Exception:raise Bad('Не удалось прочитать фото. Используйте JPG, PNG или WebP.')
def handle(env,start):
    path=env.get('PATH_INFO','/');method=env['REQUEST_METHOD'];send=lambda data,status='200 OK',headers=():response(start,data,status,headers=headers)
    if method=='GET' and path in ('/','/admin','/admin/'):
        p=ROOT/'site'/('guest.html' if path=='/' else 'admin.html');return response(start,p.read_bytes(),ctype='text/html; charset=utf-8')
    if method=='GET' and path.startswith('/static/'):
        name=path.split('/')[-1];p=ROOT/'site'/'static'/name
        types={'.css':'text/css; charset=utf-8','.js':'text/javascript; charset=utf-8','.png':'image/png','.jpg':'image/jpeg'}
        if p.is_file() and p.suffix in types:return response(start,p.read_bytes(),ctype=types[p.suffix])
    if method=='GET' and re.fullmatch(r'/photos/[a-f0-9]{64}\.jpg',path):
        p=PHOTOS/path.rsplit('/',1)[1]
        if p.is_file():return response(start,p.read_bytes(),ctype='image/jpeg')
    if path=='/api/state' and method=='GET':
        v,headers=voter(env)
        with db() as c:return send(public_state(c,v),headers=headers)
    if path=='/api/login' and method=='POST':
        data=body(env)
        if not hmac.compare_digest(str(data.get('password','')).encode(),PASSWORD.encode()):return send({'error':'Неверный пароль'},'401 Unauthorized')
        s=str(int(time.time()+43200))+'.'+secrets.token_hex(12);return send({'ok':True},headers=[cookie(env,'aw_admin',s+'.'+sign(s),43200)])
    if path=='/api/vote' and method=='POST':
        v,headers=voter(env);d=body(env);n=int(d.get('nomination',0));cid=int(d.get('candidate',0))
        with db() as c:
            c.execute('BEGIN IMMEDIATE');r=c.execute('SELECT status FROM nominations WHERE id=?',(n,)).fetchone()
            require(r and current(c)==n and r[0]=='open','Голосование по этой номинации уже закрыто или ещё не началось')
            require(c.execute('SELECT id FROM candidates WHERE id=? AND nomination=?',(cid,n)).fetchone(),'Номинант не найден')
            if c.execute('SELECT 1 FROM votes WHERE nomination=? AND voter=?',(n,v)).fetchone():return send({'error':'Ваш голос уже принят'},'409 Conflict',headers)
            c.execute('INSERT INTO votes VALUES(?,?,?,?)',(n,cid,v,int(time.time())))
        return send({'ok':True},headers=headers)
    if path.startswith('/api/admin/'):
        if not admin(env):return send({'error':'Войдите в админ-панель'},'401 Unauthorized')
        action=path.split('/')[-1]
        if action=='state' and method=='GET':
            with db() as c:return send(admin_state(c))
        if action=='qr' and method=='GET':
            url=parse_qs(env.get('QUERY_STRING','')).get('url',[''])[0];u=urlsplit(url);require(u.scheme in ('https','http') and bool(u.netloc) and len(url)<1000,'Введите корректную ссылку')
            import qrcode
            qr=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,box_size=12,border=4);qr.add_data(url);qr.make(fit=True);b=io.BytesIO();qr.make_image(fill_color='black',back_color='white').save(b,format='PNG');return response(start,b.getvalue(),ctype='image/png')
        if action=='export' and method=='GET':
            b=io.StringIO();wr=csv.writer(b,delimiter=';');wr.writerow(['Номинация','Номинант','Описание','Голоса'])
            with db() as c:
                for n in admin_state(c)['nominations']:
                    for a in n['candidates']:wr.writerow([n['title'],a['name'],a['subtitle'],a['votes']])
            return response(start,('\ufeff'+b.getvalue()).encode(),ctype='text/csv; charset=utf-8',headers=[('Content-Disposition','attachment; filename=awards-results.csv')])
        if method!='POST':return send({'error':'Метод не поддерживается'},'405 Method Not Allowed')
        d=body(env)
        if action=='logout':return send({'ok':True},headers=[cookie(env,'aw_admin','',0)])
        n=int(d.get('nomination',0))
        with db() as c:
            c.execute('BEGIN IMMEDIATE')
            if action=='hide':
                c.execute("UPDATE nominations SET status='closed' WHERE status='open'");active(c,0)
            else:
                require(1<=n<=5,'Номинация не найдена');r=c.execute('SELECT status FROM nominations WHERE id=?',(n,)).fetchone();status=r[0]
                if action=='rename':
                    title=d.get('title')
                    require(isinstance(title,str) and 0<len(title.strip())<=120,'Введите название до 120 символов')
                    c.execute('UPDATE nominations SET title=? WHERE id=?',(title.strip(),n))
                elif action in ('select','open'):
                    if action=='open':require(len(candidate_rows(c,n))>=2,'Добавьте минимум двух номинантов')
                    c.execute("UPDATE nominations SET status='closed' WHERE status='open' AND id!=?",(n,));active(c,n)
                    if action=='open':c.execute("UPDATE nominations SET status='open' WHERE id=?",(n,))
                    elif status!='closed':c.execute("UPDATE nominations SET status='ready' WHERE id=?",(n,))
                elif action=='close':c.execute("UPDATE nominations SET status='closed' WHERE id=?",(n,))
                elif action=='reset':
                    require(status!='open','Сначала закройте голосование');c.execute('DELETE FROM votes WHERE nomination=?',(n,));c.execute("UPDATE nominations SET status='ready' WHERE id=?",(n,))
                elif action in ('add','edit','delete'):
                    require(status!='open','Сначала закройте голосование');cid=int(d.get('id',0));name=str(d.get('name','')).strip();sub=str(d.get('subtitle','')).strip();require(len(name)<=120 and len(sub)<=160,'Слишком длинный текст')
                    if action=='add':
                        require(name,'Введите имя номинанта');require(len(candidate_rows(c,n))<50,'Максимум 50 номинантов');c.execute('INSERT INTO candidates(nomination,name,subtitle,photo) VALUES(?,?,?,?)',(n,name,sub,save_photo(d.get('photo'))))
                    else:
                        require(c.execute('SELECT 1 FROM candidates WHERE id=? AND nomination=?',(cid,n)).fetchone(),'Номинант не найден');require(not c.execute('SELECT 1 FROM votes WHERE nomination=? AND candidate=?',(n,cid)).fetchone(),'У номинанта есть голоса. Сначала сбросьте голосование, если это действительно необходимо.')
                        if action=='delete':c.execute('DELETE FROM candidates WHERE id=?',(cid,))
                        else:require(name,'Введите имя номинанта');c.execute('UPDATE candidates SET name=?,subtitle=? WHERE id=?',(name,sub,cid));c.execute('UPDATE candidates SET photo=? WHERE id=?',(save_photo(d['photo']),cid)) if 'photo' in d else None
                else:raise Bad('Неизвестное действие')
        with db() as c:return send(admin_state(c))
    return send({'error':'Страница не найдена'},'404 Not Found')
def application(env,start):
    try:return handle(env,start)
    except (Bad,ValueError,TypeError,KeyError) as e:return response(start,{'error':str(e) or 'Некорректный запрос'},'400 Bad Request')
    except Exception as e:
        print('ERROR',repr(e),flush=True);return response(start,{'error':'Ошибка сервера'},'500 Internal Server Error')
class Threaded(ThreadingMixIn,WSGIServer):daemon_threads=True
if __name__=='__main__':
    port=int(os.environ.get('PORT','8000'));print(f'Гости: http://localhost:{port}/  |  Админ: http://localhost:{port}/admin',flush=True)
    with make_server('0.0.0.0',port,application,server_class=Threaded) as server:server.serve_forever()
