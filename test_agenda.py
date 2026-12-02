"""Synthetic inbox-to-calendar workflow, without a model or message collector."""
import datetime as dt
import json
import threading
from http.client import HTTPConnection
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import app
import family_agent as agent
import family_agenda as agenda
import family_task_focus as focus


class AgendaTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name);data=root/'private';data.mkdir()
        (root/'家庭运行规则.md').write_text('| child-1 | 示例甲 | 男 | 10岁 | 四年级 |\n| child-2 | 示例乙 | 男 | 13岁 | 七年级 |\n')
        (root/'跟踪台账.md').write_text('| T01 | 示例甲 | 英语作业 | 2026-09-14 | 待跟进 | 虚构通知 | 完成练习 |\n| T02 | 示例乙 | 打印作业纸 | 无明确截止 | 待跟进 | 家长记录 | 选择文件 |\n')
        p=patch.multiple(app,ROOT=root,DATA=data,DB=data/'family.sqlite3');p.start();self.addCleanup(p.stop)
        self.store=app.agent_store()
        (data/'agent.json').write_text(json.dumps(dict(enabled=True,sources=[dict(id='synthetic-class',child_id='child-1',platform='wechat',name='虚构班级',cursor='0',enabled=True)])))

    def organize(self,**values):
        return focus.save(app,dict(id='T01',version=0,request_key='synthetic-organize-01',mode='next',next_action='',waiting_for='',review_on='',category='homework',published_on='2026-09-12',due_on='2026-09-14',scheduled_on='',**values))

    def school_items(self,stamp,messages,items):
        """Fictional collected messages and their school candidates; returns each candidate's pending inbox row."""
        self.store.ingest(dict(source_id='synthetic-class',expected_cursor='0',cursor=str(len(messages)),checked_at=stamp,last_message_time=stamp,
            error='',messages=[dict(id=str(i+1),time=stamp,kind='text',sender=sender,text=text,unread=False) for i,(sender,text) in enumerate(messages)]))
        for index,(title,purpose,ref,learning) in enumerate(items):
            plan=dict(school_task=dict(title=title,goal=title+'。',advice='',state='ready',policy=agent.SCHOOL_TASK_POLICY,purpose=purpose,change='new',target_id=''))
            if learning:plan['school_learning']=dict(subject=learning,goal_id='')
            self.store._save('synthetic-subject-'+str(index),'subject-fingerprint-'+str(index),[dict(child_id='child-1',kind='school',title=title,
                body=title+'。',due='',evidence=[dict(ref='message:synthetic-class:'+ref,text=messages[int(ref)-1][1])],plan=plan)],dt.datetime.fromisoformat(stamp))
        day=stamp[:10];rows={x['title']:x for x in app.calendar_snapshot(day,day)['inbox'] if x['kind']=='school'}
        return [rows[title] for title,*_ in items]

    def test_each_source_keeps_its_own_sending_time_through_store_snapshot_and_day(self):
        """One fictional maths item from four originals: its published_at stays the first notice's 15:40, while every source
        lists its own message's time (17:00 correction, a late 16:00 cross-channel QQ copy, an unknown one stays unknown)."""
        qq='qq:90007';day='2026-11-04';stamp='2026-11-04T18:20:00+08:00'
        config=json.loads((app.DATA/'agent.json').read_text())
        config['sources'].append(dict(id=qq,child_id='child-1',platform='qq',name='虚构QQ群',cursor='0',enabled=True))
        (app.DATA/'agent.json').write_text(json.dumps(config))
        first='数学：今晚完成练习三第1至5题。';later='数学更正：练习三今晚改为第1至6题。';loose='数学练习三今晚完成，记得带回。'
        self.store.ingest(dict(source_id='synthetic-class',expected_cursor='0',cursor='3',checked_at=stamp,last_message_time='2026-11-04T17:00:00+08:00',error='',
            messages=[dict(id='1',time='2026-11-04T15:40:00+08:00',kind='text',sender='示例老师',text=first,unread=False),
                      dict(id='2',time='2026-11-04T17:00:00+08:00',kind='text',sender='示例老师',text=later,unread=False),
                      dict(id='3',time='',kind='text',sender='示例助教',text=loose,unread=False)]))
        self.store.ingest(dict(source_id=qq,expected_cursor='0',cursor='9',checked_at=stamp,last_message_time='2026-11-04T16:00:00+08:00',error='',
            messages=[dict(id='9',time='2026-11-04T16:00:00+08:00',kind='text',sender='另一位老师',text=first,unread=False)]))
        texts={'message:synthetic-class:1':first,'message:synthetic-class:2':later,'message:'+qq+':9':first,'message:synthetic-class:3':loose}
        want={'message:synthetic-class:1':'2026-11-04T15:40:00+08:00','message:synthetic-class:2':'2026-11-04T17:00:00+08:00',
              'message:'+qq+':9':'2026-11-04T16:00:00+08:00','message:synthetic-class:3':''}
        senders={'message:synthetic-class:1':'示例老师','message:synthetic-class:2':'示例老师','message:'+qq+':9':'另一位老师','message:synthetic-class:3':'示例助教'}
        plan=dict(school_task=dict(title='数学：练习三',goal='完成练习三第1至6题。',advice='',state='ready',policy=agent.SCHOOL_TASK_POLICY,purpose='learning',change='new',target_id=''))
        self.store._save('synthetic-times','times-fingerprint',[dict(child_id='child-1',kind='school',title='数学：练习三',body='完成练习三第1至6题。',due='',
            evidence=[dict(ref=ref,text=text) for ref,text in texts.items()],plan=plan)],dt.datetime.fromisoformat(stamp))
        def own(pubs):return {p['ref']:p['time'] for p in pubs}
        with app.connect() as c:before='\n'.join(c.iterdump())
        row=next(x for x in app.calendar_snapshot(day,day)['inbox'] if x['kind']=='school')
        with app.connect() as c:self.assertEqual(before,'\n'.join(c.iterdump()))  # reading times writes nothing
        self.assertEqual(row['agenda']['published_at'],'2026-11-04T15:40:00+08:00')
        self.assertEqual(own(row['agenda']['publications']),want)
        result=self.store.act(dict(id=row['id'],action='accept'))
        with app.connect() as c:before='\n'.join(c.iterdump())
        item=next(x for x in app.calendar_snapshot(day,day)['inbox'] if x['task_id']==result['task_id'])
        # The item's own first publication keeps its day and time; each source carries only its own message's time.
        self.assertEqual((item['agenda']['published_on'],item['agenda']['published_at']),(day,'2026-11-04T15:40:00+08:00'))
        self.assertEqual(own(item['agenda']['publications']),want)
        self.assertEqual({p['ref']:p['sender'] for p in item['agenda']['publications']},senders)
        self.assertEqual({p['source_name'] for p in item['agenda']['publications']},{'虚构班级','虚构QQ群'})
        view=app.day_view('child-1',day)
        # Listed wherever its own facts place it (this one names no day of its own: 日期待定/undated); once, with the same id.
        rows=[i for key in ('groups','undated','upcoming') for g in view.get(key) or [] for i in g.get('items') or [] if i['task_id']==result['task_id']]
        self.assertEqual(len(rows),1,rows)
        self.assertEqual(rows[0]['published_at'],'2026-11-04T15:40:00+08:00')
        self.assertEqual(own(rows[0]['publications']),want)
        self.assertEqual(len({p['ref'] for p in rows[0]['publications']}),len(rows[0]['publications']))
        # The original-message popup reads the same message: its own time equals the listed one (unknown stays unknown).
        reader=app.agent_store(read_only=True)
        for ref,time in want.items():
            source_id,message_id=ref[8:].rsplit(':',1)
            shown=reader.message(dict(child_id='child-1',source_id=source_id,message_id=message_id),app.upload_info)
            self.assertEqual(agenda.sent_at(shown['message']['time']),time,ref)
        with app.connect() as c:
            self.assertEqual(before,'\n'.join(c.iterdump()))  # snapshot, day and popup reads change no message or task field
            # A repeated ref is one source with its own time; a colon in the QQ source id stays part of its identity.
            again=agenda.metadata(app,c,'child-1','数学：练习三','',['message:'+qq+':9','message:synthetic-class:2','message:'+qq+':9','message:synthetic-class:3'])
        self.assertEqual([(p['ref'],p['sender'],p['time']) for p in again['publications']],
                         [('message:'+qq+':9','另一位老师','2026-11-04T16:00:00+08:00'),('message:synthetic-class:2','示例老师','2026-11-04T17:00:00+08:00'),
                          ('message:synthetic-class:3','示例助教','')])

    def test_source_reads_keep_the_one_owner_guard(self):
        """_source_reads mirrors school_original_source_row: two related adopted owners of one ref are ambiguous (unmarked, its
        scoped read keeps refusing), never provenance; the original, one related owner and an unrelated held ref read as before."""
        import sqlite3
        c=sqlite3.connect(':memory:');c.row_factory=sqlite3.Row
        c.execute('CREATE TABLE agent_items (id TEXT,child_id TEXT,task_id TEXT,kind TEXT,state TEXT,plan TEXT,evidence TEXT)')
        ev=lambda *refs:json.dumps([dict(ref='message:qq:9001:'+r,text='虚构') for r in refs])
        rows=[('P',{},ev('a')),('C1',{'school_change_of':'P'},ev('x')),('C2',{'school_duplicate_of':'P'},ev('x')),
              ('C3',{'school_change_of':'P'},ev('y')),('H',{'school_change_of':'OTHER'},ev('z'))]
        for ident,plan,evidence in rows:
            c.execute('INSERT INTO agent_items VALUES (?,?,?,?,?,?,?)',(ident,'child-1','T9','school','accepted',json.dumps(plan),evidence))
        c.execute('INSERT INTO agent_items VALUES (?,?,?,?,?,?,?)',('Q','child-2','T9','school','accepted','{}',ev('w')))
        proposal=c.execute("SELECT * FROM agent_items WHERE id='P'").fetchone()
        refs=['message:qq:9001:'+r for r in 'axyzw']
        self.assertEqual(agenda._source_reads(c,dict(id='T9'),proposal,refs),
                         {'message:qq:9001:a':'task','message:qq:9001:y':'task','message:qq:9001:z':'source'})

    def test_subject_grouping_keeps_same_subject_sources_apart_and_admin_course_items_out_of_learning(self):
        stamp='2026-11-04T18:20:00+08:00'
        rows=self.school_items(stamp,[('数学老师甲','今晚做练习二第1、2题。'),('数学老师乙','今晚做练习二第4题。'),('英语老师乙','今晚跟读Unit 5两遍；另外，明天体育课带跳绳，不要求在家训练。')],
            [('数学：练习二第1、2题','learning','1','数学'),('数学：练习二第4题','learning','2','数学'),('英语：跟读Unit 5两遍','learning','3','英语'),('明天体育课带跳绳','admin','3','')])
        math1,math2,english,rope=rows
        self.assertEqual([x['agenda']['subjects'] for x in rows],[['数学'],['数学'],['英语'],['体育']])
        # Same subject, different teachers: still two items with their own publications; never merged or re-dated.
        self.assertNotEqual(math1['id'],math2['id'])
        self.assertEqual([p['sender'] for p in math1['agenda']['publications']],['数学老师甲'])
        self.assertEqual([p['sender'] for p in math2['agenda']['publications']],['数学老师乙'])
        # The PE item is a course admin to-do: no learning subject, no learning goal, no training homework.
        self.assertEqual((rope['agenda']['category'],rope['agenda']['subject_basis']),('todo','own_words'))
        self.assertEqual(english['agenda']['subject_basis'],'saved')
        with app.connect() as c:before='\n'.join(c.iterdump())
        app.calendar_snapshot('2026-11-04','2026-11-06');app.tasks()
        with app.connect() as c:
            self.assertEqual(before,'\n'.join(c.iterdump()))  # Grouping is a read: no merge, rewrite or goal is written.
            self.assertFalse(c.execute("SELECT 1 FROM sqlite_master WHERE name='learning_goals'").fetchone() and c.execute('SELECT 1 FROM learning_goals').fetchone())
        # A recipient never names the subject; the item's own words do.
        self.assertEqual(agenda.named_subjects('请家长签署同意书后，明早交给数学课代表'),[])
        self.assertEqual(agenda.named_subjects('待核对：英语老师：今晚跟读'),[])

    def test_subject_grouping_separates_general_unknown_and_counts_cross_subject_once(self):
        stamp='2026-11-04T18:40:00+08:00'
        rows=self.school_items(stamp,[('班主任','请家长签署校外活动同意书后交回。'),('老师甲','完成第3页。'),('科学老师','科学和美术共同完成一张海报。'),('老师乙','数学做练习四第1题；英语抄写Unit 6单词一遍。')],
            [('签署校外活动同意书','admin','1',''),('完成第3页','learning','2',''),('科学和美术共同完成海报','learning','3',''),('数学：练习四第1题','learning','4','数学'),('英语：抄写Unit 6单词一遍','learning','4','英语')])
        consent,page,poster,math,english=rows
        self.assertEqual(consent['agenda']['subject_state'],'general')
        self.assertEqual((page['agenda']['subject_state'],page['agenda']['subjects']),('unknown',[]))  # Not guessed from the sender or a sibling.
        self.assertEqual(poster['agenda']['subjects'],['科学','美术'])
        snap=app.calendar_snapshot('2026-11-04','2026-11-04')
        self.assertEqual(len([x for x in snap['inbox'] if x['id']==poster['id']]),1)  # One card, one count, both subjects.
        accepted={}
        for row in (poster,math,english):
            accepted[row['id']]=self.store.act(dict(id=row['id'],action='accept',expected_updated=stamp),school_auto=True)['task_id']
            collected=next(x for x in app.calendar_snapshot('2026-11-04','2026-11-04')['inbox'] if x['task_id']==accepted[row['id']])
            self.assertEqual(collected['agenda'],row['agenda'])  # Accepting keeps the subjects it was filed under.
        app.save_task(dict(id=accepted[math['id']],status='已完成',note='虚构家长核对完成'))
        inbox={x['task_id']:x for x in app.calendar_snapshot('2026-11-04','2026-11-04')['inbox'] if x['kind']=='task'}
        self.assertTrue(inbox[accepted[math['id']]]['closed'])
        self.assertFalse(inbox[accepted[english['id']]]['closed'])  # Same message, separate actions: separate states.
        self.assertFalse(inbox[accepted[poster['id']]]['closed'])

    def test_subject_grouping_keeps_dates_states_corrections_and_children_apart(self):
        today=dt.datetime.now(app.dt.timezone(app.dt.timedelta(hours=8))).date()
        days={name:(today+dt.timedelta(days=n)).isoformat() for name,n in (('today',0),('overdue',-2),('later',3))}
        made={}
        for name,due in (('today',days['today']),('overdue',days['overdue']),('later',days['later']),('undated',''),('cancelled',days['today'])):
            made[name]=app.new_task(dict(child='示例甲',title='数学：练习'+name,action='完成练习',due=due,category='homework',request_key='synthetic-subject-day-'+name))['id']
        app.save_task(dict(id=made['cancelled'],status=next(s for s in app.TASK_CLOSED if s!='已完成'),note='虚构老师取消'))
        other=app.new_task(dict(child='示例乙',title='数学：示例乙练习',action='完成',due=days['today'],category='homework',request_key='synthetic-subject-other-child'))['id']
        snap=app.calendar_snapshot(days['overdue'],days['later'])
        inbox={x['id']:x for x in snap['inbox']}
        self.assertTrue(all(inbox[i]['agenda']['subjects']==['数学'] for i in made.values()))
        self.assertEqual(inbox[made['overdue']]['agenda']['due_on'],days['overdue'])  # Overdue keeps its own day, never re-dated to today.
        self.assertEqual(inbox[made['undated']]['agenda']['due_on'],'')
        self.assertTrue(inbox[made['cancelled']]['closed'])
        self.assertEqual(inbox[other]['child_ids'],['child-2'])
        self.assertFalse(any(x['id']==other for x in snap['inbox'] if 'child-1' in x['child_ids']))
        # A dated item still carries from its own publication until closed; grouping never moves it into earlier days.
        self.assertEqual([x['day'] for x in snap['agenda'] if x['id']==made['later']],[(today+dt.timedelta(days=n)).isoformat() for n in range(4)])
        # Oral capture keeps its own subject, then a parent's correction wins, replays, conflicts safely and reopens.
        store=app.study_store();key='synthetic-subject-capture-0001'
        saved=store.save_item(dict(child_id='child-1',day=days['today'],request_key=key,title='科学观察记录',subject='科学'))
        ident=saved['saved_item_id']
        task=next(t for t in app.tasks() if t['id']==ident)
        self.assertEqual((task['agenda']['subjects'],task['agenda']['subject_basis']),(['科学'],'saved'))
        base=dict(id=ident,mode='next',next_action='',waiting_for='',review_on='')
        version=task['focus']['version']
        with app.connect() as c:before='\n'.join(c.iterdump())
        for bad in ('数学·数学','综合·数学','长'*13):
            with self.assertRaises(focus.FocusError):focus.save(app,dict(base,version=version,request_key='synthetic-subject-bad-'+str(len(bad)),subject=bad))
        with self.assertRaises(focus.FocusError) as stale:focus.save(app,dict(base,version=version+5,request_key='synthetic-subject-stale',subject='数学'))
        self.assertEqual(stale.exception.status,409)
        with app.connect() as c:self.assertEqual(before,'\n'.join(c.iterdump()))  # Failures write nothing.
        corrected=focus.save(app,dict(base,version=version,request_key='synthetic-subject-fix',subject='数学'))
        self.assertEqual((corrected['task']['agenda']['subjects'],corrected['task']['agenda']['subject_basis']),(['数学'],'parent'))
        self.assertTrue(focus.save(app,dict(base,version=version,request_key='synthetic-subject-fix',subject='数学'))['request_replayed'])
        with self.assertRaises(focus.FocusError) as reused:focus.save(app,dict(base,version=version,request_key='synthetic-subject-fix',subject='英语'))
        self.assertEqual(reused.exception.status,409)
        reopened=next(t for t in app.tasks() if t['id']==ident)
        self.assertEqual(reopened['agenda']['subjects'],['数学'])
        self.assertEqual(reopened['source'],task['source'])  # The child's own capture stays the item's source.
        general=focus.save(app,dict(base,version=reopened['focus']['version'],request_key='synthetic-subject-general',subject='综合'))['task']
        self.assertEqual(general['agenda']['subject_state'],'general')
        auto=focus.save(app,dict(base,version=general['focus']['version'],request_key='synthetic-subject-auto',subject=''))['task']
        self.assertEqual((auto['agenda']['subjects'],auto['agenda']['subject_basis']),(['科学'],'saved'))
        legacy=focus.save(app,dict(base,version=auto['focus']['version'],request_key='synthetic-subject-old-client',next_action='先读题'))['task']
        self.assertEqual(legacy['agenda']['subjects'],['科学'])  # An old client without the field keeps the saved choice.

    def test_subject_reading_keeps_a_joint_result_admin_purpose_and_whole_course_names_apart(self):
        stamp='2026-11-04T19:00:00+08:00'
        rows=self.school_items(stamp,[('科学老师','科学和美术共同完成一张校园树叶海报；数学做练习五第2题；英语跟读Unit 7。'),('老师丙','请在老师发的卷子上签字，明天交。'),
                                      ('班主任','请家长在校外活动同意书上勾参加或不参加并签字，明天交回。'),('老师丁','阅读美术史小故事一篇。')],
            [('科学、美术：共同完成一张海报','learning','1','科学'),('数学：练习五第2题','learning','1','数学'),('英语：跟读Unit 7','learning','1','英语'),
             ('卷子签字交回','admin','2',''),('校外活动同意书签字交回','admin','3',''),('阅读美术史小故事','unknown','4','')])
        poster,math,english,paper,consent,history=rows
        # The saved learning subject names the learning outcome only; the item's own title keeps both courses of its one poster.
        self.assertEqual((poster['agenda']['subjects'],poster['agenda']['subject_state']),(['科学','美术'],'known'))
        self.assertEqual([math['agenda']['subjects'],english['agenda']['subjects']],[['数学'],['英语']])  # Siblings never inherit each other's courses.
        snap=app.calendar_snapshot('2026-11-04','2026-11-04')
        self.assertEqual(len([x for x in snap['inbox'] if x['id']==poster['id']]),1)
        # An admin purpose is what the item is for, not proof of no subject; only its own non-course matter is.
        self.assertEqual((paper['agenda']['subject_state'],paper['agenda']['subjects'],paper['agenda']['category']),('unknown',[],'todo'))
        self.assertEqual((consent['agenda']['subject_state'],consent['agenda']['subjects']),('general',[]))
        # A listed course word inside a longer noun is not that course; a saved course keeps its whole name.
        self.assertEqual((history['agenda']['subject_state'],history['agenda']['subjects']),('unknown',[]))
        self.assertEqual(agenda.named_subjects('美术史手抄报；科学馆参观'),[])
        self.assertEqual(agenda.named_subjects('道德与法治：交通安全'),['道德与法治'])
        self.assertEqual([agenda.saved_subjects(x) for x in ('美术史','道德与法治','科学与美术','科学·美术·音乐·劳动')],[['美术史'],['道德与法治'],['科学','美术'],['科学','美术','音乐','劳动']])
        self.assertEqual(agenda.subject_fields('美术史：读书报告',saved='美术史')['subjects'],['美术史'])
        # A parent's to-do category is not a subject check, and an own family plan naming no course stays general.
        todo=app.new_task(dict(child='示例甲',title='准备材料',action='准备好',due='',category='todo',request_key='synthetic-subject-family-todo'))['id']
        self.assertEqual(next(x for x in app.calendar_snapshot('2026-11-04','2026-11-04')['inbox'] if x['id']==todo)['agenda']['subject_state'],'unknown')
        self.assertEqual(agenda.subject_fields('游泳',no_subject=True)['subject_state'],'general')

    def test_subject_correction_over_http_replays_a_lost_receipt_and_reopens(self):
        server=app.ThreadingHTTPServer(('127.0.0.1',0),app.Handler);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        def request(path,obj=None):
            c=HTTPConnection('127.0.0.1',server.server_port,timeout=10)
            try:
                c.request('GET' if obj is None else 'POST',path,None if obj is None else json.dumps(obj,ensure_ascii=False).encode(),
                          {} if obj is None else {'X-Family-Token':app.TOKEN,'Content-Type':'application/json'})
                r=c.getresponse();return r.status,json.loads(r.read())
            finally:c.close()
        ident=app.new_task(dict(child='示例甲',title='科学、美术：共同完成一张海报',action='完成海报',due='',category='homework',request_key='synthetic-subject-http-poster'))['id']
        def task():return next(t for t in request('/api/state')[1]['tasks'] if t['id']==ident)
        first=task();self.assertEqual(first['agenda']['subjects'],['科学','美术'])
        with patch.object(app.family_llm,'_chat_json',side_effect=AssertionError('No model when filing a subject')):
            base=dict(id=ident,version=first['focus']['version'],request_key='synthetic-subject-http-fix',mode='next',next_action='',waiting_for='',review_on='',subject='美术史')
            code,saved=request('/api/task/focus',base);self.assertEqual(code,200,saved)
            self.assertEqual((saved['task']['agenda']['subjects'],saved['task']['agenda']['subject_basis']),(['美术史'],'parent'))
            # The receipt was lost: the same key and body replay the one change instead of writing it twice.
            code,again=request('/api/task/focus',base);self.assertEqual(code,200,again);self.assertTrue(again['request_replayed'])
            self.assertEqual(request('/api/task/focus',dict(base,subject='数学'))[0],409)
            self.assertEqual(request('/api/task/focus',dict(base,request_key='synthetic-subject-http-stale',subject='数学'))[0],409)
            reopened=task();self.assertEqual((reopened['agenda']['subjects'],reopened['focus']['version']),(['美术史'],first['focus']['version']+1))
            code,auto=request('/api/task/focus',dict(base,version=reopened['focus']['version'],request_key='synthetic-subject-http-auto',subject=''));self.assertEqual(code,200,auto)
            self.assertEqual(task()['agenda']['subjects'],['科学','美术'])

    def test_task_carries_until_closed_and_undated_stays_inbox(self):
        result=self.organize();self.assertEqual(result['focus']['version'],1)
        self.assertEqual(result['task']['agenda']['due_on'],'2026-09-14')
        self.assertTrue(self.organize()['request_replayed'])
        snap=app.calendar_snapshot('2026-09-11','2026-09-16')
        self.assertEqual([x['day'] for x in snap['agenda'] if x['id']=='T01'],['2026-09-12','2026-09-13','2026-09-14','2026-09-15','2026-09-16'])
        self.assertFalse(any(x['id']=='T02' for x in snap['agenda']))
        t=next(x for x in snap['inbox'] if x['id']=='T02');self.assertEqual(t['agenda']['category'],'todo');self.assertEqual(t['child_ids'],['child-2'])
        app.save_task(dict(id='T01',status='已完成',note='虚构家长核对完成'))
        tomorrow=(dt.datetime.now(app.dt.timezone(app.dt.timedelta(hours=8))).date()+dt.timedelta(days=1)).isoformat()
        self.assertFalse(any(x['id']=='T01' for x in app.calendar_snapshot(tomorrow,tomorrow)['agenda']))
        self.assertTrue(next(x for x in app.calendar_snapshot(tomorrow,tomorrow)['inbox'] if x['id']=='T01')['closed'])
        app.save_task(dict(id='T01',status='待跟进',note='虚构恢复'))
        self.assertTrue(any(x['id']=='T01' for x in app.calendar_snapshot(tomorrow,tomorrow)['agenda']))

    def test_date_evidence_not_collection_time_and_read_is_pure(self):
        self.assertEqual(agenda.sent_day('2026-09-11T18:00:00Z'),'2026-09-12')
        self.assertEqual(agenda.deadline('今晚完成作业','2026-09-12'),'2026-09-12')
        self.assertEqual(agenda.deadline('今晚朗读Unit2第8页两遍。','2026-09-12'),'2026-09-12')
        self.assertEqual(agenda.deadline('今晚听Unit3录音一次。','2026-09-12'),'2026-09-12')
        self.assertEqual(agenda.deadline('今天发的英语资料。明天是否有录音还不知道。','2026-09-12'),'')
        self.assertEqual(agenda.deadline('今天要订正的语文作业答案','2026-09-23'),'2026-09-23')
        self.assertEqual(agenda.deadline('明天提交回执','2026-09-30'),'2026-10-01')
        for text in ['今天学习了第二课','2026-02-30前完成','今晚完成作业，明天提交回执']:
            self.assertEqual(agenda.deadline(text,'2026-09-12'),'')
        self.assertEqual(agenda.deadline('明天提交回执',''),'')
        today=dt.datetime.now(app.dt.timezone(app.dt.timedelta(hours=8))).date().isoformat()
        unknown=dict(agenda=dict(published_on='',due_on='2099-12-31',scheduled_on=''),closed=False)
        self.assertTrue(agenda.visible_on(unknown,today))
        app.calendar_snapshot('2026-09-12','2026-09-13')
        with app.connect() as c:before='\n'.join(c.iterdump())
        app.calendar_snapshot('2026-09-12','2026-09-13')
        with app.connect() as c:self.assertEqual(before,'\n'.join(c.iterdump()))

    def test_counted_reading_after_a_unit_name_keeps_its_original_action_date(self):
        cases=[('明天Unit 3课文读两遍','2026-10-06'),
               ('明天（10月6日）Unit 3课文读两遍，朗读录音上传班级作业区','2026-10-06'),
               ('10月7日Unit 3课文读2次','2026-10-07')]
        for text,expected in cases:
            with self.subTest(text=text):self.assertEqual(agenda.deadline(text,'2026-10-05'),expected)
        notice='明天（10月6日）Unit 3课文读两遍，朗读录音上传班级作业区；10月7日前完成练习卷第1–4题，做完检查。'
        self.assertEqual(agenda.deadlines(notice,'2026-10-05'),{'2026-10-06','2026-10-07'})
        self.assertEqual(agenda.deadline(notice,'2026-10-05'),'','mixed dates still need an exact per-action basis')

    def test_direct_revision_and_parent_actions_keep_explicit_dates(self):
        for text,expected in [
            ('2026-10-07复习错题第1至2题，写出订正过程，不必打印。','2026-10-07'),
            ('2026-10-07复习数学错题第1至2题，写出订正过程。','2026-10-07'),
            ('2026-10-08打印独立活动回执，家长签字后由孩子交回，无需盖章。','2026-10-08'),
            ('2026-10-08家长签字后让孩子交回回执。','2026-10-08'),
            ('明天请打印练习卷。','2026-10-05'),
            ('明天家长签字。','2026-10-05'),
            ('明天盖章后交回表格。','2026-10-05')]:
            with self.subTest(text=text):self.assertEqual(agenda.deadline(text,'2026-10-04'),expected)
        self.assertEqual(agenda.deadlines('2026-10-07复习错题；2026-10-08打印回执。','2026-10-04'),{'2026-10-07','2026-10-08'})
        self.assertEqual(agenda.deadline('2026-10-07复习错题；2026-10-08打印回执。','2026-10-04'),'')

    def test_new_action_dates_do_not_turn_announcements_or_unknowns_into_deadlines(self):
        for text in ['明天公布Unit 3复习资料','明天英语复习资料已发','2026-10-08打印机使用指南',
                     '明天打印安排另行通知','明天签字要求待定','明天无需打印',
                     '明天公布打印回执说明','明天，打印回执','明天；复习错题',
                     '复习错题，时间未定','2026-02-30打印回执']:
            with self.subTest(text=text):self.assertEqual(agenda.deadline(text,'2026-10-04'),'')
        self.assertEqual(agenda.deadline('明天复习错题',''),'')

    def test_reading_dates_do_not_cross_clause_or_another_date_or_invent_an_action(self):
        for text in ['明天Unit 3课文。读两遍','明天Unit 3课文；读两遍',
                     '明天Unit 3课文，读两遍','10月6日Unit 3资料已发',
                     '明天公布Unit 3复习资料','明天（10月6日）Unit 3课文资料']:
            with self.subTest(text=text):self.assertEqual(agenda.deadline(text,'2026-10-05'),'')
        self.assertEqual(agenda.deadlines('明天10月7日Unit 3课文读两遍','2026-10-05'),{'2026-10-07'})
        self.assertEqual(agenda.deadline('明天Unit 3课文读两遍',''),'')

    def test_relative_and_parenthetical_reading_dates_must_agree(self):
        self.assertEqual(agenda.deadlines('明天（10月6日）Unit 3课文读两遍','2026-10-05'),{'2026-10-06'})
        for text in ['明天（10月7日）Unit 3课文读两遍','明天（10月7日）朗读Unit 3课文']:
            with self.subTest(text=text):
                self.assertEqual(agenda.deadlines(text,'2026-10-05'),{'2026-10-06','2026-10-07'})
                self.assertEqual(agenda.deadline(text,'2026-10-05'),'')

    def test_legacy_tasks_and_pending_school_items_use_two_categories_without_writes(self):
        homework=['英语：朗读第二课','今天抄写课文','寓言阅读单','订正练习册']
        todos=['打印英语练习纸','核对作业平台入口','阅读与练习册署名','听写成绩反馈',
               '数学用品清单','周末活动登记','填写确认书','[图片内容未读取]']
        with app.connect() as c:
            before='\n'.join(c.iterdump())
            for titles,category in [(homework,'homework'),(todos,'todo')]:
                for title in titles:
                    for prefix in ['','待核对：']:
                        row=agenda.metadata(app,c,'child-1',prefix+title,'')
                        self.assertEqual(row['category'],category,title)
                        self.assertFalse(row['category_confirmed'])
                        self.assertEqual(row['due_on'],'')
            self.assertEqual(agenda.metadata(app,c,'child-1',homework[0],'',focus={'category':'todo'})['category'],'todo')
            self.assertEqual(agenda.metadata(app,c,'child-1',homework[0],'',focus={'category':'unknown'})['category'],'todo')
            self.assertEqual(before,'\n'.join(c.iterdump()))

    def test_chinese_deadlines_and_single_day_windows_share_send_date_rules(self):
        cases=[('截止时间：2026 年 2 月 18 日','2026-02-18'),('2026年2月18日前完成','2026-02-18'),
               ('选课时间为2月14日8:30‑18:00❗','2026-02-14'),('报名时间：2月14日08:30至18:00','2026-02-14')]
        for text,expected in cases:self.assertEqual(agenda.deadline(text,'2026-02-10'),expected,text)
        for text in ['2月14日开始活动','截止时间：2月30日','截止时间：3月14日','选课时间为2月14日开始',
                     '报名时间为2月14日8:30至2月16日18:00','选课时间为2月14日8:30至28:00','报名时间为2月14日22:00至8:00',
                     '截止时间：2月14日；截止时间：2月16日']:
            self.assertEqual(agenda.deadline(text,'2026-02-10'),'',text)
        self.assertEqual(agenda.deadline('截止时间：2月14日',''),'')
        self.assertEqual(agenda.deadline('截止时间：2026年2月14日',''),'2026-02-14')

    def test_relative_weekdays_and_dated_tests_ground_on_the_sending_day(self):
        monday='2026-09-14'
        cases=[('下周一美术课请带一盒水彩笔','2026-09-21'),('本周五（09月18日）英语单元测验，范围Unit 1到Unit 3','2026-09-18'),
               ('本周五英语单元测验','2026-09-18'),('周五交','2026-09-18'),('下周三前交','2026-09-23'),('这周日前上交','2026-09-20'),
               ('星期四听写第二单元','2026-09-17'),('礼拜二穿校服','2026-09-15'),('周一交','2026-09-14'),('下周日带','2026-09-27'),
               # The subject and a Latin unit name between the date and the exam word must not drop the date.
               ('本周五（09月18日）英语Unit1-3单元测验','2026-09-18'),('本周五英语Unit1-3单元测验','2026-09-18'),
               ('本周五（09月18日）英语Unit1-3单元测验，请复习','2026-09-18'),('周五数学Unit 5 期中考试','2026-09-18')]
        for text,expected in cases:self.assertEqual(agenda.deadline(text,monday),expected,text)
        # Recurring, past, ranged, unanchored or bare event dates are not deadlines.
        for text in ['每周五交作业','上周五交的作业','每个星期五交作业','上个星期五交的作业','下下周五交作业',
                     '周一到周三交作业','本周五到下周一提交','下周一至三交作业','下周一到周三春游','周末愉快','2月14日开始活动','周五']:
            self.assertEqual(agenda.deadline(text,monday),'',text)
        notice='本周五英语复习，数学考试时间另行通知'
        self.assertEqual(agenda.deadline(notice,monday),'2026-09-18','the explicitly dated revision retains its own date')
        self.store.ingest(dict(source_id='synthetic-class',expected_cursor='0',cursor='1',checked_at=monday+'T08:00:00+08:00',
            last_message_time=monday+'T08:00:00+08:00',error='',messages=[dict(id='1',time=monday+'T08:00:00+08:00',kind='text',
            sender='虚构老师',text=notice,unread=False)]))
        with app.connect() as c:
            self.assertEqual(agenda.metadata(app,c,'child-1','英语复习','',['message:synthetic-class:1'])['due_on'],'2026-09-18')
            self.assertEqual(agenda.metadata(app,c,'child-1','数学：考试','',['message:synthetic-class:1'])['due_on'],'','the revision date cannot cross a comma into the unknown exam')
        self.assertEqual(agenda.deadline('周五交',''),'')
        self.assertEqual(agenda.deadline('本周一交','2026-09-16'),'','a weekday already gone this week stays for review')
        notice='今天英语作业：抄写单词。本周五（09月18日）英语单元测验。另外下周一美术课请带一盒水彩笔。'
        self.assertEqual(agenda.deadline(notice,monday),'','several dated requirements need per-item dates')
        self.assertEqual(agenda.deadlines(notice,monday),{'2026-09-14','2026-09-18','2026-09-21'})

    def test_correction_and_legacy_focus_migration_preserve_deadline_original(self):
        self.organize()
        request=dict(id='T01',version=1,request_key='synthetic-correct-02',mode='later',next_action='',waiting_for='',review_on='2026-09-20',category='unknown',published_on='',due_on='',scheduled_on='2026-09-16')
        focus.save(app,request)
        t=app.tasks()[0];self.assertEqual(t['due'],'2026-09-14');self.assertEqual(t['agenda']['due_on'],'')
        self.assertEqual([x['day'] for x in app.calendar_snapshot('2026-09-12','2026-09-17')['agenda'] if x['id']=='T01'],['2026-09-16'])
        with self.assertRaises(focus.FocusError):focus.save(app,dict(request,request_key='synthetic-stale-03',due_on='2026-09-15'))
        with self.assertRaises(focus.FocusError):focus.save(app,dict(request,version=2,request_key='synthetic-invalid-04',scheduled_on='2026-02-30'))

    def test_school_inbox_publication_acceptance_has_no_duplicate(self):
        stamp='2026-09-12T16:00:00+08:00';now=dt.datetime.fromisoformat(stamp)
        self.store.ingest(dict(source_id='synthetic-class',expected_cursor='0',cursor='1',checked_at=stamp,last_message_time='2026-09-11T18:00:00Z',error='',messages=[dict(id='1',time='2026-09-11T18:00:00Z',kind='text',sender='示例老师',text='英语作业：今晚完成练习。',unread=False)]))
        self.store._save('synthetic-job','synthetic-fingerprint',[dict(child_id='child-1',kind='school',title='待核对：英语作业',body='核对今晚练习',evidence=[dict(ref='message:synthetic-class:1',text='英语作业：今晚完成练习。')])],now)
        s=app.calendar_snapshot('2026-09-12','2026-09-13');row=next(x for x in s['inbox'] if x['kind']=='school')
        self.assertEqual(row['agenda']['published_on'],'2026-09-12');self.assertEqual(row['agenda']['due_on'],'2026-09-12')
        self.assertEqual(row['agenda']['published_at'],'2026-09-12T02:00:00+08:00')
        publication=dict(ref='message:synthetic-class:1',source_name='虚构班级',sender='示例老师',time='2026-09-12T02:00:00+08:00')
        self.assertEqual(row['agenda']['publications'],[publication])
        self.assertEqual(row['child_ids'],['child-1'])
        result=self.store.act(dict(id=row['id'],action='accept'))
        s=app.calendar_snapshot('2026-09-12','2026-09-13')
        self.assertFalse(any(x['id']==row['id'] for x in s['inbox']))
        self.assertEqual(len([x for x in s['inbox'] if x['task_id']==result['task_id']]),1)
        accepted=next(x for x in s['inbox'] if x['task_id']==result['task_id']);self.assertEqual(accepted['agenda']['published_on'],'2026-09-12')
        self.assertEqual(accepted['agenda']['publications'],[publication])
        with app.connect() as c:
            other=agenda.metadata(app,c,'child-2','英语作业','',['message:synthetic-class:1'])
        self.assertEqual(other['published_on'],'');self.assertEqual(other['due_on'],'')
        self.assertEqual(other['publications'],[])
        with app.connect() as c:
            payload=json.loads(c.execute("SELECT payload FROM agent_messages WHERE source_id=? AND id=?",('synthetic-class','1')).fetchone()[0])
            payload['text']='英语作业按课本要求，明天提交报名回执。'
            c.execute("UPDATE agent_messages SET payload=? WHERE source_id=? AND id=?",(json.dumps(payload),'synthetic-class','1'))
            separate=agenda.metadata(app,c,'child-1','英语作业','',['message:synthetic-class:1'])
        self.assertEqual(separate['due_on'],'')

    def test_same_day_supplements_keep_first_publication_without_changing_originals(self):
        stamps=['2026-10-05T16:10:00+08:00','2026-10-05T16:13:00+08:00','2026-10-05T16:14:00+08:00']
        messages=[dict(id=str(i+1),time=stamp,kind='text',sender='虚构英语发布者',
            text=text,unread=False) for i,(stamp,text) in enumerate(zip(stamps,
                ['10月7日前完成练习卷。','补充练习卷：第4题选做。','题目与家长参考分别打印。']))]
        self.store.ingest(dict(source_id='synthetic-class',expected_cursor='0',cursor='3',
            checked_at=stamps[-1],last_message_time=stamps[-1],error='',messages=messages))
        refs=['message:synthetic-class:'+str(i) for i in (1,2,3)]
        with app.connect() as c:
            before='\n'.join(c.iterdump())
            value=agenda.metadata(app,c,'child-1','英语：完成练习卷','2026-10-07',refs)
            reverse=agenda.metadata(app,c,'child-1','英语：完成练习卷','2026-10-07',list(reversed(refs)))
            self.assertEqual(value['published_on'],'2026-10-05')
            self.assertEqual(value['published_at'],stamps[0]);self.assertEqual(reverse['published_at'],stamps[0])
            self.assertEqual(value['due_on'],'2026-10-07')
            self.assertEqual([p['ref'] for p in value['publications']],refs)
            sibling=agenda.metadata(app,c,'child-2','英语：完成练习卷','',refs)
            self.assertEqual(sibling['publications'],[]);self.assertEqual(sibling['published_at'],'')
            self.assertEqual(before,'\n'.join(c.iterdump()))

    def test_publication_context_keeps_distinct_messages_and_checks_current_binding(self):
        stamp='2026-10-02T08:10:00+08:00'
        self.store.ingest(dict(source_id='synthetic-class',expected_cursor='0',cursor='1',checked_at=stamp,
                              last_message_time=stamp,error='',messages=[dict(id=str(n),time=stamp,kind='text',
                              sender='同名发言人' if n<3 else '',sender_id='synthetic-'+str(n),text='虚构要求',unread=False) for n in (1,2,3)]))
        refs=['message:synthetic-class:'+str(n) for n in (1,2,1,3,404)]
        with app.connect() as c:
            before='\n'.join(c.iterdump())
            result=agenda.metadata(app,c,'child-1','虚构要求','',refs)
            self.assertEqual(result['publications'],[dict(ref='message:synthetic-class:'+str(n),source_name='虚构班级',
                                                        sender='同名发言人' if n<3 else '',time=agenda.sent_at(stamp)) for n in (1,2,3)])
            self.assertEqual(before,'\n'.join(c.iterdump()))
        config=json.loads((app.DATA/'agent.json').read_text());config['sources'][0]['child_id']='child-2'
        (app.DATA/'agent.json').write_text(json.dumps(config))
        with app.connect() as c:
            for child in ('child-1','child-2'):
                self.assertEqual(agenda.metadata(app,c,child,'虚构要求','',refs)['publications'],[])

    def test_pending_school_inbox_keeps_newer_review_first(self):
        for day,label in [('2026-09-06','较早待核对'),('2026-09-07','较新待核对')]:
            self.store._save('synthetic-'+day,'fingerprint-'+day,[dict(child_id='child-1',kind='school',title=label,body='虚构学校消息',evidence=[])],dt.datetime.fromisoformat(day+'T12:00:00+08:00'))
        rows=[x for x in app.calendar_snapshot('2026-09-08','2026-09-08')['inbox'] if x['kind']=='school']
        self.assertEqual([x['title'] for x in rows],['较新待核对','较早待核对'])

    def test_pending_school_uses_agent_purpose_before_title_keywords(self):
        stamp='2026-09-08T16:00:00+08:00'
        cases=[('learning','待核对：学校安排','homework'),('admin','英语作业报名通知','todo'),
               ('unknown','英语作业图片未读','todo'),('learning','英语：单元测验','todo')]
        self.store.ingest(dict(source_id='synthetic-class',expected_cursor='0',cursor='1',checked_at=stamp,
                               last_message_time=stamp,error='',messages=[dict(id='1',time=stamp,kind='text',sender='示例老师',text='虚构学校要求',unread=False)]))
        for index,(purpose,title,_) in enumerate(cases):
            self.store._save('synthetic-category-'+str(index),'fingerprint-'+str(index),[dict(
                child_id='child-1',kind='school',title=title,body='原要求待补全',due='',
                evidence=[dict(ref='message:synthetic-class:1',text='虚构学校要求')],
                plan={'school_task':{'state':'review','purpose':purpose,'title':title}})],dt.datetime.fromisoformat(stamp))
        app.calendar_snapshot('2026-09-08','2026-09-08')
        with app.connect() as c:before='\n'.join(c.iterdump())
        rows=[x for x in app.calendar_snapshot('2026-09-08','2026-09-08')['inbox'] if x['kind']=='school']
        self.assertEqual({x['title']:x['agenda']['category'] for x in rows},{title:category for _,title,category in cases})
        self.assertTrue(all(x['agenda']['published_on']=='2026-09-08' and not x['agenda']['due_on'] for x in rows))
        self.assertTrue(all(not x['agenda']['category_confirmed'] for x in rows))
        with app.connect() as c:self.assertEqual(before,'\n'.join(c.iterdump()))

    def test_collected_school_keeps_purpose_dates_and_parent_category_override(self):
        stamp='2026-09-12T16:00:00+08:00';now=dt.datetime.fromisoformat(stamp)
        cases=[('learning','看图讲述故事','homework'),('admin','作业平台签到','todo'),
               ('learning','数学：单元测验','todo'),('unknown','英语作业资料','todo')]
        self.store.ingest(dict(source_id='synthetic-class',expected_cursor='0',cursor='4',checked_at=stamp,
            last_message_time=stamp,error='',messages=[dict(id=str(i+1),time=stamp,kind='text',sender='示例老师',
                text=title+'，2026-09-13前完成。',unread=False) for i,(_,title,_) in enumerate(cases)]))
        saved=[]
        for index,(purpose,title,category) in enumerate(cases):
            brief=dict(title=title,goal=title+'。',advice='',state='review' if purpose=='unknown' else 'ready',
                       policy=agent.SCHOOL_TASK_POLICY,purpose=purpose,change='new',target_id='')
            key='synthetic-collected-purpose-'+str(index)
            self.store._save(key,'fingerprint-'+str(index),[dict(child_id='child-1',kind='school',title=title,
                body=brief['goal'],due='2026-09-13',evidence=[dict(ref='message:synthetic-class:'+str(index+1),text=title)],
                plan=dict(school_task=brief))],now)
            pending=next(x for x in app.calendar_snapshot('2026-09-12','2026-09-13')['inbox'] if x['kind']=='school' and x['title']==title)
            self.assertEqual(pending['agenda']['category'],category)
            result=self.store.act(dict(id=pending['id'],action='accept',expected_updated=stamp),school_auto=purpose!='unknown')
            collected=next(x for x in app.calendar_snapshot('2026-09-12','2026-09-13')['inbox'] if x['task_id']==result['task_id'])
            self.assertEqual(collected['agenda'],pending['agenda'])
            self.assertEqual(collected['child_ids'],['child-1'])
            self.assertFalse(collected['agenda']['category_confirmed'])
            with app.connect() as c:source=c.execute('SELECT source FROM manual_tasks WHERE id=?',(result['task_id'],)).fetchone()[0]
            self.assertIn('message:synthetic-class:'+str(index+1),source)
            saved.append((result['task_id'],source,pending['agenda']))
        ident,source,original=saved[0]
        for version,category in enumerate(('todo','unknown','homework')):
            focus.save(app,dict(id=ident,version=version,request_key='synthetic-purpose-override-'+str(version),
                mode='next',next_action='',waiting_for='',review_on='',category=category,
                published_on=original['published_on'],due_on=original['due_on'],scheduled_on=''))
            row=next(x for x in app.tasks() if x['id']==ident)
            self.assertEqual(row['agenda']['category'],'todo' if category=='unknown' else category)
            self.assertEqual(row['agenda']['category_confirmed'],category!='unknown')
            self.assertEqual(row['source'],source)
            for field in ('published_on','published_at','due_on','publications'):
                self.assertEqual(row['agenda'][field],original[field])
        with app.connect() as c:before='\n'.join(c.iterdump())
        app.tasks();app.calendar_snapshot('2026-09-12','2026-09-13')
        with app.connect() as c:self.assertEqual(before,'\n'.join(c.iterdump()))

    def test_collected_purpose_requires_exact_task_child_and_school_origin(self):
        stamp='2026-09-12T16:00:00+08:00';now=dt.datetime.fromisoformat(stamp)
        self.store.ingest(dict(source_id='synthetic-class',expected_cursor='0',cursor='1',checked_at=stamp,
            last_message_time=stamp,error='',messages=[dict(id='1',time=stamp,kind='text',sender='示例老师',text='看图讲述一个故事。',unread=False)]))
        for case,child,kind,state,target in [('wrong-task','child-1','school','accepted','different-task'),
                ('wrong-child','child-2','school','accepted',''),('wrong-kind','child-1','care','accepted',''),
                ('not-accepted','child-1','school','dismissed','')]:
            key='synthetic-invalid-purpose-'+case;ident='synthetic-task-'+case
            self.store._save(key,'fingerprint',[dict(child_id=child,kind=kind,title='看图讲述故事',body='看图讲述一个故事。',
                evidence=[dict(ref='message:synthetic-class:1',text='看图讲述一个故事。')],
                plan=dict(school_task=dict(purpose='learning')))],now)
            with app.connect() as c:
                origin=c.execute('SELECT id FROM agent_items WHERE job_id=?',(key,)).fetchone()[0]
                c.execute('UPDATE agent_items SET state=?,task_id=? WHERE id=?',(state,target or ident,origin))
                c.execute('INSERT INTO manual_tasks VALUES(?,?,?,?,?,?,?)',(ident,'示例甲','看图讲述故事','无明确截止','待跟进',
                    'Agent建议:'+origin+'\nmessage:synthetic-class:1','看图讲述一个故事。'))
        app.calendar_snapshot('2026-09-12','2026-09-13')
        with app.connect() as c:before='\n'.join(c.iterdump())
        rows=[x for x in app.calendar_snapshot('2026-09-12','2026-09-13')['inbox'] if x['id'].startswith('synthetic-task-')]
        self.assertEqual(len(rows),4)
        self.assertTrue(all(x['agenda']['category']=='todo' and not x['agenda']['category_confirmed'] for x in rows))
        self.assertTrue(all(x['child_ids']==['child-1'] for x in rows))
        with app.connect() as c:self.assertEqual(before,'\n'.join(c.iterdump()))

    def test_rewritten_exam_title_borrows_the_exam_clause_deadline(self):
        # The interpreter usually rewrites an exam title (subject prefix, weekday suffix), so it is no
        # longer a literal substring of the notice clause. The dated test must still ground its date so
        # the result reminder can fire; a non-exam sibling in the same message must not borrow that date.
        stamp='2026-09-15T08:00:00+08:00'  # a Tuesday send day, so 本周五 grounds to 2026-09-18
        text='各位家长好：本周五（09月18日）英语Unit1-3单元测验，请复习。今天作业：抄写Unit3单词每个两遍。'
        self.store.ingest(dict(source_id='synthetic-class',expected_cursor='0',cursor='1',checked_at=stamp,last_message_time=stamp,error='',
                               messages=[dict(id='9',time=stamp,kind='text',sender='示例老师',text=text,unread=False)]))
        with app.connect() as c:
            exam=agenda.metadata(app,c,'child-1','英语：Unit1-3单元测验（本周五）','',['message:synthetic-class:9'])
            homework=agenda.metadata(app,c,'child-1','英语：抄写Unit3单词每个两遍','',['message:synthetic-class:9'])
        self.assertEqual(exam['due_on'],'2026-09-18')
        self.assertEqual(homework['due_on'],'')

        text='本周五英语单元测验，英语期中考试时间另行通知，数学期中考试时间另行通知。'
        self.store.ingest(dict(source_id='synthetic-class',expected_cursor='1',cursor='2',checked_at=stamp,last_message_time=stamp,error='',
                               messages=[dict(id='10',time=stamp,kind='text',sender='示例老师',text=text,unread=False)]))
        with app.connect() as c:
            english=agenda.metadata(app,c,'child-1','英语：单元测验','',['message:synthetic-class:10'])
            english_midterm=agenda.metadata(app,c,'child-1','英语：期中考试','',['message:synthetic-class:10'])
            math=agenda.metadata(app,c,'child-1','数学：期中考试','',['message:synthetic-class:10'])
        self.assertEqual(english['due_on'],'2026-09-18')
        self.assertEqual(english_midterm['due_on'],'')
        self.assertEqual(math['due_on'],'')

        text='本周五英语Unit1单元测验，下周一英语Unit2单元测验，英语Unit3单元测验时间另行通知。'
        self.store.ingest(dict(source_id='synthetic-class',expected_cursor='2',cursor='3',checked_at=stamp,last_message_time=stamp,error='',
                               messages=[dict(id='11',time=stamp,kind='text',sender='示例老师',text=text,unread=False)]))
        with app.connect() as c:
            unit1=agenda.metadata(app,c,'child-1','英语：Unit1单元测验','',['message:synthetic-class:11'])
            unit2=agenda.metadata(app,c,'child-1','英语：Unit2单元测验','',['message:synthetic-class:11'])
            unit3=agenda.metadata(app,c,'child-1','英语：Unit3单元测验','',['message:synthetic-class:11'])
        self.assertEqual(unit1['due_on'],'2026-09-18')
        self.assertEqual(unit2['due_on'],'2026-09-21')
        self.assertEqual(unit3['due_on'],'')

        text='本周五体育测试。下周一信息Unit1小测。'
        self.store.ingest(dict(source_id='synthetic-class',expected_cursor='3',cursor='4',checked_at=stamp,last_message_time=stamp,error='',
                               messages=[dict(id='12',time=stamp,kind='text',sender='示例老师',text=text,unread=False)]))
        with app.connect() as c:
            exact=agenda.metadata(app,c,'child-1','体育测试','',['message:synthetic-class:12'])
            rewritten=agenda.metadata(app,c,'child-1','信息：Unit1小测（下周一）','',['message:synthetic-class:12'])
        self.assertEqual(exact['due_on'],'2026-09-18')
        self.assertEqual(rewritten['due_on'],'2026-09-21')

    def test_wish_capture_promotion_and_retry_preserve_one_task(self):
        today=dt.datetime.now(app.dt.timezone(app.dt.timedelta(hours=8))).date().isoformat()
        obj=dict(child='示例甲',title='想做一份观察手册',action='留下一份自己的观察',due='2099-12-31',box='wish',category='homework',advice='先选择一种植物',request_key='synthetic-wish-capture-01')
        task=app.new_task(obj);ident=task['id']
        self.assertEqual(app.new_task(obj)['id'],ident)
        self.assertFalse(any(x['id']==ident for x in app.calendar_snapshot(today,today)['agenda']))
        self.assertFalse(any(x['id']==ident for x in app.study_store().snapshot('child-1',today)['available_tasks']))
        with self.assertRaises(app.family_study.StudyError):app.study_store().save_item(dict(child_id='child-1',day=today,request_key='synthetic-wish-study-reject',task_id=ident))
        with self.assertRaises(app.TaskError):app.new_task(dict(obj,title='重复请求的另一标题'))
        with app.connect() as c:before=c.execute('SELECT COUNT(*) FROM manual_tasks').fetchone()[0]
        with self.assertRaises(focus.FocusError):app.new_task(dict(obj,request_key='synthetic-invalid-create',category='bad'))
        with app.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM manual_tasks').fetchone()[0],before)
        result=focus.save(app,dict(id=ident,version=1,request_key='synthetic-wish-promotion',mode='next',next_action='先画出叶子的形状',waiting_for='',review_on='',box='inbox',title='完成植物观察手册',goal='一页图画和自己的观察',scheduled_on=today))
        self.assertEqual(result['task']['title'],'完成植物观察手册')
        self.assertEqual(result['task']['action'],'一页图画和自己的观察')
        self.assertEqual(result['task']['original_action'],obj['action'])
        snap=app.calendar_snapshot(today,today)
        self.assertEqual(len([x for x in snap['agenda'] if x['id']==ident]),1)
        self.assertEqual(app.new_task(obj)['focus']['box'],'inbox')  # An old capture retry cannot undo promotion.
        with app.connect() as c:self.assertEqual(c.execute('SELECT COUNT(*) FROM manual_tasks').fetchone()[0],before)

    def test_school_task_goal_and_advice_are_separate(self):
        agent=app.family_agent;text='语文习作：介绍一个熟悉的地方，写出两个特点。开头方式任选。不规定字数。'
        evidence=[dict(ref='message:synthetic-class:1',text=text,time='2026-09-12T12:00:00+08:00')]
        result=dict(proposals=[dict(title_quote='语文习作',focus='school',due='',learning_subject='语文',learning_goal_id='',evidence=[dict(ref=evidence[0]['ref'])],task_title='语文：完成地方介绍习作',task_goal='介绍一个熟悉地方，写出两个特点；开头任选，未规定字数。',task_advice='可以先说说最想介绍的两个特点。',task_state='ready',task_reason='已读学校习作要求明确。',task_change='new',task_target_id='',task_purpose='learning',task_submission='')])
        with patch.object(agent.family_llm,'_chat_json',return_value=result):
            selected=agent._select('school',evidence,dict(id='child-1'),as_of='2026-09-12',data_path=self.tmp.name,school_goals=[])[0]
        self.assertEqual(selected['title'],'语文：完成地方介绍习作')
        self.assertNotIn('可以',selected['body'])
        self.assertIn('可以',selected['plan']['school_task']['advice'])
        self.assertEqual(selected['evidence'][0]['text'],text)
        selected.update(child_id='child-1',kind='school')
        self.store._save('synthetic-brief-job','synthetic-brief-fp',[selected],dt.datetime.fromisoformat('2026-09-12T12:00:00+08:00'))
        row=next(x for x in self.store.snapshot()['items'] if x['kind']=='school')
        accepted=self.store.act(dict(id=row['id'],action='accept'))
        task=next(t for t in app.tasks() if t['id']==accepted['task_id'])
        self.assertEqual(task['action'],selected['body']);self.assertEqual(task['advice'],selected['plan']['school_task']['advice'])


if __name__=='__main__':unittest.main()
