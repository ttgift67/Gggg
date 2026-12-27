import express from 'express';
import pg from 'pg';
import crypto from 'crypto';
const {BOT_TOKEN,DATABASE_URL,ADMIN_IDS='',PORT=3000}=process.env;
if(!BOT_TOKEN||!DATABASE_URL) throw new Error('Нужны BOT_TOKEN и DATABASE_URL');
const db=new pg.Pool({connectionString:DATABASE_URL});
await db.query(`
create table if not exists users(id bigint primary key,name text,bal int not null default 500,tower jsonb,daily date);
create table if not exists promos(code text primary key,owner bigint,amount int,uses int,used bigint[] not null default '{}');
create table if not exists funds(cat text primary key,total bigint not null default 0);`);

const app=express();
app.use(express.json());
app.use((q,r,next)=>{r.set({'Access-Control-Allow-Origin':'*','Access-Control-Allow-Headers':'Content-Type,X-Init-Data'});q.method==='OPTIONS'?r.end():next()});

// проверка, что запрос действительно пришёл из Telegram
function tgUser(data=''){
  const p=new URLSearchParams(data),hash=p.get('hash');p.delete('hash');
  const str=[...p].map(([k,v])=>`${k}=${v}`).sort().join('\n');
  const key=crypto.createHmac('sha256','WebAppData').update(BOT_TOKEN).digest();
  if(crypto.createHmac('sha256',key).update(str).digest('hex')!==hash) return null;
  if(Date.now()/1000-p.get('auth_date')>86400) return null;
  return JSON.parse(p.get('user'));
}
const fail=m=>{throw {msg:m}};
const int=(v,min=1,max=1e6)=>Number.isInteger(v)&&v>=min&&v<=max?v:fail('Неверное число');
const pay=(u,n)=>{if(u.bal<n)fail('Недостаточно звёзд');u.bal-=n};
// каждое действие идёт в транзакции, чтобы нельзя было потратить звёзды дважды
function api(path,fn){app.post(path,async(q,r)=>{
  const t=tgUser(q.get('X-Init-Data'));if(!t)return r.status(401).json({error:'Откройте через Telegram'});
  const c=await db.connect();
  try{await c.query('begin');
    await c.query('insert into users(id,name) values($1,$2) on conflict(id) do update set name=$2',[t.id,(t.username||'').toLowerCase()]);
    const u=(await c.query('select * from users where id=$1 for update',[t.id])).rows[0];
    const out=await fn(u,q.body||{},c)||{};
    await c.query('update users set bal=$2,tower=$3,daily=$4 where id=$1',[u.id,u.bal,u.tower,u.daily]);
    await c.query('commit');r.json({...out,bal:u.bal});
  }catch(e){await c.query('rollback');if(!e.msg)console.error(e);r.status(400).json({error:e.msg||'Ошибка сервера'})}
  finally{c.release()}
})}

api('/me',()=>{});
api('/daily',async(u,b,c)=>{const x=await c.query('select 1 from users where id=$1 and daily=current_date',[u.id]);if(x.rowCount)fail('Уже забрали');u.bal+=50;u.daily=new Date().toISOString().slice(0,10)});

// кейсы: [приз, шанс в %]
const CASES={
 ultra:{price:1000,items:[[500,20],[600,18],[700,16],[800,14],[900,12],[1000,11],[2500,7],[5000,2]]},
 ludo:{price:10000,items:[[7800,25],[8000,22],[9000,20],[10000,15],[10500,10],[15000,6],[20000,2]]}};
api('/case',(u,b)=>{const k=CASES[b.id]||fail('Нет кейса');pay(u,k.price);
  let n=crypto.randomInt(100);const [win]=k.items.find(([,w])=>(n-=w)<0);u.bal+=win;return{win}});

// 777: 8% три семёрки (x5), 26% другие три одинаковых (x2)
api('/slot',(u,b)=>{const bet=int(b.bet,10);pay(u,bet);
  const S=['🍒','🍋','🔔','⭐'],one=()=>S[crypto.randomInt(4)],n=crypto.randomInt(100);
  let reels,x=0;
  if(n<8){reels=['7','7','7'];x=5}else if(n<34){const s=one();reels=[s,s,s];x=2}
  else{do reels=[one(),one(),one()];while(reels[0]===reels[1]&&reels[1]===reels[2])}
  u.bal+=bet*x;return{reels,win:bet*x}});

// башня: [клеток на этаже, безопасных], 8 этажей
const LV={easy:[4,3],mid:[3,2],hard:[2,1],ultra:[4,1]};
const mult=(lv,f)=>Math.floor(95*(LV[lv][0]/LV[lv][1])**f)/100;
api('/tower/start',(u,b)=>{if(u.tower)fail('Игра уже идёт');if(!LV[b.level])fail('Нет уровня');const bet=int(b.bet,10,10000);pay(u,bet);u.tower={bet,level:b.level,floor:0};return{game:u.tower}});
const cash=u=>{const g=u.tower,win=Math.floor(g.bet*mult(g.level,g.floor));u.bal+=win;u.tower=null;return{win}};
api('/tower/step',(u,b)=>{const g=u.tower||fail('Начните игру');const [all,safe]=LV[g.level];int(b.cell,0,all-1);
  if(crypto.randomInt(all)>=safe){u.tower=null;return{lost:true}}
  g.floor++;if(g.floor===8)return cash(u);return{floor:g.floor,x:mult(g.level,g.floor)}});
api('/tower/cash',u=>{if(!u.tower?.floor)fail('Сначала пройдите этаж');return cash(u)});

// свой промокод: сумма всех активаций списывается с создателя
api('/promo/create',async(u,b,c)=>{const code=String(b.code||'').trim().toUpperCase();if(!/^[A-ZА-Я0-9]{4,16}$/.test(code))fail('Код: 4–16 букв или цифр');
  const amount=int(b.amount),uses=int(b.uses,1,1000);pay(u,amount*uses);
  const x=await c.query('insert into promos(code,owner,amount,uses) values($1,$2,$3,$4) on conflict do nothing',[code,u.id,amount,uses]);if(!x.rowCount)fail('Код занят')});
api('/promo/use',async(u,b,c)=>{const p=(await c.query('select * from promos where code=$1 for update',[String(b.code||'').trim().toUpperCase()])).rows[0];
  if(!p||p.used.length>=p.uses)fail('Промокод не действует');if(p.owner===u.id||p.used.includes(u.id))fail('Вам нельзя');
  await c.query('update promos set used=array_append(used,$2::bigint) where code=$1',[p.code,u.id]);u.bal+=p.amount;return{win:p.amount}});

const FUNDS=['newbie_stars','collectors','admins','owner','deposit'];
api('/donate',async(u,b,c)=>{if(!FUNDS.includes(b.cat))fail('Нет такой цели');const n=int(b.amount);pay(u,n);
  await c.query('insert into funds values($1,$2) on conflict(cat) do update set total=funds.total+$2',[b.cat,n])});

api('/admin/give',async(u,b,c)=>{if(!ADMIN_IDS.split(',').includes(String(u.id)))fail('Нет доступа');
  const n=int(b.amount);if(String(b.name).toLowerCase()===u.name){u.bal+=n;return}
  const x=await c.query('update users set bal=bal+$2 where name=$1',[String(b.name).toLowerCase(),n]);if(!x.rowCount)fail('Игрок не найден')});

app.listen(PORT,()=>console.log('OK',PORT));
