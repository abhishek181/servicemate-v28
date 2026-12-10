import os, sys, tempfile
os.environ["GEMINI_API_KEY"]="placeholder"; sys.path.insert(0,".")
from src.db import init_db
from src.memory import MemoryManager, estimate_tokens
tmp=tempfile.mkdtemp(); db=os.path.join(tmp,"t.db"); init_db(db_path=db, reset=True); mm=MemoryManager(db_path=db)
pairs=[("Hi, Bruno has sensitive skin","Noted, I can help with grooming for Bruno."),("What are your hours?","Open Tuesday to Sunday, 9:30 AM to 7:00 PM."),
 ("Check slots for Bruno on 2026-11-20","Found 2 eligible open slots: SLOT_01 10:00, SLOT_03 14:00."),("What about the 21st?","SLOT_05 at 15:00 is open."),
 ("Which groomer is on the 20th?","Ananya on both slots."),("Does Bruno need an add-on?","Undercoat De-shedding Brush-out is suggested."),
 ("How long is a Full Groom?","Large dogs need a 120 minute slot."),("Book Bruno for the 20th at 10:00","Book Full Groom for Bruno on 2026-11-20 at 10:00. Shall I go ahead?"),
 ("Yes","Confirmed booking for Bruno."),("Show my bookings","BK_9001 on 2026-11-21 and the new booking on 2026-11-20.")]
hist=[]
for u,b in pairs: hist+=[{"role":"user","content":u},{"role":"assistant","content":b}]
print("history: %d messages, %d tokens if all kept" % (len(hist), estimate_tokens("\n".join(m['role'].upper()+': '+m['content'] for m in hist))))
print("%-16s %-8s %-10s %-9s %s" % ("strategy","k","tokens","dropped","turn-1 remark (sensitive skin) / booking made at turn 8 still visible"))
for strat,k in (("sliding_window",4),("sliding_window",6),("sliding_window",10),("rolling_summary",6),("rolling_summary",10)):
    text,summ,dropped=mm.format_stm(hist,strategy=strat,window_k=k)
    low=text.lower()
    print("%-16s %-8d %-10d %-9d %s / %s" % (strat,k,estimate_tokens(text),dropped,"yes" if "sensitive skin" in low else "NO","yes" if "shall i go ahead" in low or "confirmed booking" in low else "NO"))
