"""Run python3 test_task_feedback.py. Temporary synthetic files/SQLite; no household services or models."""
import io
import json
import os
from pathlib import Path
import tempfile
from unittest.mock import patch


def dump(app):
    with app.connect() as connection: return '\n'.join(connection.iterdump())

def refused(app, body, code, status=None):
    before=dump(app)
    try: app.save_task_feedback(body)
    except (app.RecordError,app.TaskError) as error:
        assert error.code==code and (status is None or error.status==status),(error.code,error.status,str(error))
    else: raise AssertionError('expected '+code)
    assert dump(app)==before,'a refused submission must leave saved data unchanged'


with tempfile.TemporaryDirectory(prefix='synthetic-task-feedback-') as folder:
    root=Path(folder); data=root/'private'; data.mkdir()
    with patch.dict(os.environ, {'FAMILY_DATA':str(data)}):
        import app
    with patch.multiple(app, ROOT=root, DATA=data, DB=data/'family.sqlite3'):
        (root/'家庭运行规则.md').write_text('| child-1 | 示例甲 | 男 | 10岁 | 四年级 |\n| child-2 | 示例乙 | 女 | 8岁 | 二年级 |\n')
        (root/'跟踪台账.md').write_text('| T01 | 示例甲 | 虚构听写 | 本周 | 待跟进 | 虚构学校通知 | 虚构要求 |\n'
                                   '| T02 | 示例乙 | 虚构写作 | 本周 | 待跟进 | 虚构学校通知 | 虚构要求 |\n')
        def upload(name,content):
            return app.save_upload(io.BytesIO(content),len(content),name)['id']
        audio=upload('synthetic-voice.txt',b'synthetic original one');photo=upload('synthetic-photo.txt',b'synthetic original two')
        other=upload('synthetic-other.txt',b'synthetic other child original')
        key='synthetic-feedback-0001'
        body=dict(task_id='T01',child='示例甲',day='2026-09-20',request_key=key,attachments=[audio])

        # Media only: no invented note/transcript, linked to the task, and the task is not completed.
        first=app.save_task_feedback(body)
        assert first['ok'] and not first['replayed'] and not first['completion_changed']
        assert first['record']['source']=='事项:T01' and first['feedback']['note']==first['feedback']['transcript']==''
        assert [a['id'] for a in first['feedback']['attachments']]==[audio] and first['feedback']['attachments'][0]['url']=='/upload/'+audio
        assert first['task']['update'] is None and first['task']['history']==[] and first['task']['feedback_ids']==[first['record_id']]
        saved=next(r for r in app.snapshot()['records'] if r['id']==first['record_id'])
        assert saved['category']=='学习进展' and saved['title']=='反馈：虚构听写' and saved['attachments']==[audio] and saved['transcript_state']==''

        # Retry returns the same record even if the task was retitled meanwhile; a changed body under the same key is refused.
        (root/'跟踪台账.md').write_text((root/'跟踪台账.md').read_text().replace('虚构听写','虚构听写（改）'))
        before=dump(app);again=app.save_task_feedback(dict(body))
        assert again['replayed'] and again['record_id']==first['record_id'] and dump(app)==before
        refused(app,body|dict(note='虚构不同内容'),'request_conflict',409)
        refused(app,body|dict(complete=True,expected_updated=''),'request_conflict',409)

        # Missing/wrong-child task, missing/other-child media, empty feedback and transcript rules.
        refused(app,body|dict(task_id='T99',request_key='synthetic-feedback-0002'),'task_missing',404)
        refused(app,body|dict(child='示例乙',request_key='synthetic-feedback-0003'),'record_task_mismatch',409)
        refused(app,body|dict(task_id='T02',request_key='synthetic-feedback-0004'),'record_task_mismatch',409)
        refused(app,dict(task_id='T01',child='示例甲',day='2026-09-20',request_key='synthetic-feedback-0005'),'feedback_empty',400)
        refused(app,body|dict(request_key='synthetic-feedback-0006',transcript='虚构转写'),'invalid_record')
        refused(app,dict(task_id='T01',child='示例甲',day='2026-09-20',request_key='synthetic-feedback-0007',transcript='虚构转写',transcript_state='待核对'),'invalid_record')
        refused(app,body|dict(request_key='synthetic-feedback-0008',complete='yes'),'invalid_record')
        before=dump(app)
        try: app.save_task_feedback(body|dict(request_key='synthetic-feedback-0009',attachments=['f'*32]))
        except ValueError as error: assert '附件不存在' in str(error) and dump(app)==before
        else: raise AssertionError('missing upload accepted')
        app.save_task_feedback(dict(task_id='T02',child='示例乙',day='2026-09-20',request_key='synthetic-feedback-0010',attachments=[other],category='家长观察'))
        refused(app,body|dict(request_key='synthetic-feedback-0011',attachments=[other]),'feedback_media_other_child',409)

        # Correction keeps the original and history; the same correction again is not a conflict; a stale one changes nothing.
        created=first['feedback']['created']
        fix=dict(task_id='T01',child='示例甲',record_id=first['record_id'],expected_created=created,
                 note='虚构：第三个字写错',transcript='虚构转写：这个词听不出',transcript_state='待核对')
        fixed=app.save_task_feedback(fix)
        assert not fixed['replayed'] and fixed['feedback']['created']!=created and fixed['feedback']['transcript_state']=='待核对'
        assert [a['id'] for a in fixed['feedback']['attachments']]==[audio] and fixed['feedback']['day']=='2026-09-20'
        before=dump(app);same=app.save_task_feedback(dict(fix))
        assert same['replayed'] and dump(app)==before
        refused(app,fix|dict(transcript='虚构旧页面改动',transcript_state='已核对'),'feedback_conflict',409)
        refused(app,fix|dict(expected_created=fixed['feedback']['created'],attachments=[photo]),'feedback_original_required',400)
        refused(app,fix|dict(task_id='T02',child='示例乙'),'feedback_task_mismatch',409)
        checked=app.save_task_feedback(fix|dict(expected_created=fixed['feedback']['created'],transcript='虚构转写：这个词听不出来',transcript_state='已核对',attachments=[audio,photo]))
        assert checked['feedback']['transcript_state']=='已核对' and [a['id'] for a in checked['feedback']['attachments']]==[audio,photo]
        with app.connect() as c:
            history=[json.loads(r['previous']) for r in c.execute('SELECT previous FROM revisions WHERE record_id=? ORDER BY id',(first['record_id'],))]
        assert [h['transcript'] for h in history]==['','虚构转写：这个词听不出'] and all(audio in h['attachments'] for h in history)
        visible=app.record_history(first['record_id'])
        assert visible['current']['transcript']=='虚构转写：这个词听不出来'
        assert visible['history'][0]['previous']['transcript']=='虚构转写：这个词听不出'
        assert visible['history'][0]['previous']['transcript_state']=='待核对'
        # The ordinary record dialog leaves a saved transcript alone.
        app.save_record(dict(id=first['record_id'],child='示例甲',day='2026-09-20',category='学习进展',title='反馈：虚构听写',note='虚构普通更正',source='事项:T01'))
        assert next(r for r in app.snapshot()['records'] if r['id']==first['record_id'])['transcript']=='虚构转写：这个词听不出来'

        # A reviewed answer cannot be submitted against a photo record corrected in another session.
        stale_basis=dict(record_id=first['record_id'],created=checked['feedback']['created'],photo_ids=[photo])
        reviewed=dict(task_id='T01',child='示例甲',day='2026-09-20',request_key='synthetic-feedback-review-001',
                      note='虚构家长核对批改',attachments=[photo],review_basis=stale_basis)
        refused(app,reviewed,'review_basis_changed',409)
        refused(app,reviewed|dict(review_basis=stale_basis|dict(photo_ids=[[1]])),'review_basis_invalid',400)
        current_basis=stale_basis|dict(created=next(r for r in app.snapshot()['records'] if r['id']==first['record_id'])['created'])
        refused(app,reviewed|dict(attachments=[audio],review_basis=current_basis),'review_basis_changed',409)
        accepted=app.save_task_feedback(reviewed|dict(review_basis=current_basis))
        assert accepted['record']['source']=='事项:T01' and accepted['feedback']['attachments'][0]['id']==photo
        before=dump(app)
        app.save_record(dict(id=first['record_id'],child='示例甲',day='2026-09-20',category='学习进展',title='反馈：虚构听写',note='虚构再次更正',source='事项:T01'))
        changed=dump(app)
        assert app.save_task_feedback(reviewed|dict(review_basis=current_basis))['replayed']
        assert dump(app)==changed and changed!=before
        correction=dict(task_id='T01',child='示例甲',record_id=accepted['record_id'],
                        expected_created=accepted['feedback']['created'],note='虚构家长更正批改依据',
                        review_basis=current_basis)
        refused(app,correction,'review_basis_changed',409)
        correction['review_basis']=current_basis|dict(created=next(r for r in app.snapshot()['records'] if r['id']==first['record_id'])['created'])
        corrected=app.save_task_feedback(correction)
        assert corrected['feedback']['note']=='虚构家长更正批改依据'
        assert app.save_task_feedback(correction)['replayed']

        # Explicit completion and feedback are saved together or not at all.
        done=body|dict(request_key='synthetic-feedback-0020',attachments=[photo],complete=True)
        refused(app,done,'task_conflict',409)
        app.save_task(dict(id='T01',status='进行中',note='虚构别处更新'))
        refused(app,done|dict(expected_updated=''),'task_conflict',409)
        with patch.object(app.family_study,'task_changed',side_effect=app.sqlite3.OperationalError('synthetic failure')):
            before=dump(app)
            try: app.save_task_feedback(done|dict(expected_updated=app.snapshot()['tasks'][0]['update']['updated']))
            except app.sqlite3.Error: pass
            else: raise AssertionError('failure not raised')
            assert dump(app)==before,'feedback must not remain when completion failed'
        current=next(t for t in app.snapshot()['tasks'] if t['id']=='T01')['update']['updated']
        completed=app.save_task_feedback(done|dict(expected_updated=current))
        assert completed['completion_changed'] and completed['task']['update']['status']=='已完成'
        assert completed['task']['update']['note']==app.TASK_CHECK_NOTE and completed['record_id'] in completed['task']['feedback_ids']

        # A task reopened elsewhere is not completed again by a retry; a completed task takes more feedback without reopening.
        stamp=completed['task']['update']['updated']
        app.save_task(dict(id='T01',status='待跟进',note='虚构别处撤销',expected_updated=stamp))
        retry=app.save_task_feedback(done|dict(expected_updated=current))
        assert retry['replayed'] and not retry['completion_changed'] and retry['task']['update']['status']=='待跟进'
        app.save_task(dict(id='T01',status='已完成',note='虚构完成依据'))
        before_task=next(t for t in app.snapshot()['tasks'] if t['id']=='T01')
        more=app.save_task_feedback(body|dict(request_key='synthetic-feedback-0021',attachments=[],note='虚构：完成后再补充'))
        after_task=next(t for t in app.snapshot()['tasks'] if t['id']=='T01')
        assert not more['completion_changed'] and after_task['update']==before_task['update'] and after_task['history']==before_task['history']
        noop=app.save_task_feedback(body|dict(request_key='synthetic-feedback-0022',attachments=[],note='虚构：已完成再确认',complete=True))
        assert not noop['completion_changed'] and noop['task']['update']==before_task['update']

        # Retrying an identical correction cannot reapply completion after a separate reopening.
        correction=dict(task_id='T01',child='示例甲',record_id=more['record_id'],
                        expected_created=more['feedback']['created'],note='虚构更正',complete=True)
        corrected=app.save_task_feedback(correction)
        app.save_task(dict(id='T01',status='待跟进',note='虚构更正后撤销完成'))
        before=dump(app); replay=app.save_task_feedback(correction)
        assert replay['replayed'] and not replay['completion_changed'] and dump(app)==before

        # Exercise the HTTP dispatch and CSRF boundary, using only a temporary loopback server.
        import http.client
        import threading
        server=app.ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
        worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
        try:
            def post(token,payload=body):
                client=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
                try:
                    client.request('POST','/api/task/feedback',json.dumps(payload),
                                   {'Content-Type':'application/json','X-Family-Token':token})
                    response=client.getresponse(); return response.status,json.loads(response.read())
                finally: client.close()
            assert post('invalid-token')[0]==403
            before=dump(app)
            status,result=post(app.snapshot()['token'])
            assert status==409 and result['code']=='request_record_changed' and dump(app)==before
            status,result=post(app.snapshot()['token'],body|dict(request_key='synthetic-feedback-0022',attachments=[],note='虚构：已完成再确认',complete=True))
            assert status==200 and result['replayed'] and result['record_id']==noop['record_id'] and dump(app)==before
            # Grading may include four question images and a separate answer sheet; printing remains four.
            from test_print import png
            photos=[upload('synthetic-review-%d.png'%n,png(n+2)) for n in range(5)]
            def review_post(payload,token):
                client=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
                try:
                    client.request('POST','/api/print/homework/draft',json.dumps(payload),
                                   {'Content-Type':'application/json','X-Family-Token':token})
                    response=client.getresponse();return response.status,json.loads(response.read())
                finally:client.close()
            selected=dict(question_sources=[dict(type='upload',id=i) for i in photos])
            before=dump(app)
            with patch.object(app.family_llm,'homework_reference_draft',return_value=dict(text='虚构核对结果',items=1,wrong_items=0,unknown_items=1,coverage='仅这些照片')) as model:
                assert review_post(selected|dict(purpose='review'),'invalid-token')[0]==403
                assert review_post(selected,app.TOKEN)[0]==400
                assert review_post(selected|dict(purpose='other'),app.TOKEN)[0]==400
                assert model.call_count==0
                status,result=review_post(selected|dict(purpose='review'),app.TOKEN)
                assert status==200 and len(model.call_args.args[0])==5 and model.call_args.kwargs['review'] is True
                assert dump(app)==before,'draft request must not write records or print jobs'
            original=app.save_task_feedback(dict(task_id='T01',child='示例甲',day='2026-09-20',request_key='synthetic-five-image-original',attachments=photos))
            basis=dict(record_id=original['record_id'],created=original['feedback']['created'],photo_ids=photos)
            full=dict(task_id='T01',child='示例甲',day='2026-09-20',request_key='synthetic-five-image-review',attachments=photos,note='虚构已核对批改',review_basis=basis)
            saved=app.save_task_feedback(full);before=dump(app)
            assert app.save_task_feedback(full)['replayed'] and dump(app)==before
            refused(app,full|dict(request_key='synthetic-five-image-other',review_basis=basis|dict(photo_ids=photos+[photos[0]])),'review_basis_invalid',400)
            assert len(saved['feedback']['attachments'])==5
        finally: server.shutdown();server.server_close();worker.join()

        # New feedback without its own subject is filed under the subject its task card shows: parent correction first, then
        # saved subject or own words. Unknown and no-course items stay empty; a joint item stays one record; retries, explicit
        # request subjects, corrections of stored records and the other child keep their own saved subject.
        from types import SimpleNamespace
        (root/'跟踪台账.md').write_text((root/'跟踪台账.md').read_text()
            +'| T03 | 示例甲 | 数学：虚构练习第1至4题 | 本周 | 待跟进 | 虚构学校通知 | 虚构要求 |\n'
            +'| T04 | 示例甲 | 虚构回执签字 | 本周 | 待跟进 | 虚构学校通知 | 虚构要求 |\n'
            +'| T05 | 示例乙 | 科学：虚构观察记录 | 本周 | 待跟进 | 虚构学校通知 | 虚构要求 |\n'
            +'| T06 | 示例甲 | 数学与科学虚构联合小报 | 本周 | 待跟进 | 虚构学校通知 | 虚构要求 |\n')
        def card(task_id): return next(t for t in app.tasks() if t['id']==task_id)['agenda']
        def fed(task_id,key,child='示例甲',**extra):
            return app.save_task_feedback(dict(task_id=task_id,child=child,day='2026-09-21',request_key=key,note='虚构进展',**extra))
        def focus(task_id,subject):
            version=next(t for t in app.tasks() if t['id']==task_id)['focus'].get('version',0)
            app.family_task_focus.save(SimpleNamespace(**vars(app)),dict(id=task_id,version=version,request_key='synthetic-focus-'+task_id+str(version),
                mode='next',next_action='虚构下一步',waiting_for='',review_on='',subject=subject))
        assert card('T03')['subjects']==['数学'] and card('T03')['subject_state']=='known'
        math=fed('T03','synthetic-subject-0001')
        assert math['feedback']['subject']=='数学' and not math['completion_changed'] and math['task']['update'] is None
        assert next(r for r in app.snapshot()['records'] if r['id']==math['record_id'])['subject']=='数学'
        # A check of that original carries the task's subject as well.
        up=upload('synthetic-subject-answer.txt',b'synthetic child answer')
        answer=fed('T03','synthetic-subject-0002',attachments=[up])
        check=fed('T03','synthetic-subject-0003',attachments=[up],review_basis=dict(record_id=answer['record_id'],created=answer['feedback']['created'],photo_ids=[up]))
        assert answer['feedback']['subject']==check['feedback']['subject']=='数学'
        # The parent's correction wins; a retry keeps what its first save stored; clearing reopens the task's own words.
        focus('T03','语文')
        assert card('T03')['subjects']==['语文'] and card('T03')['subject_basis']=='parent'
        before=dump(app);again=fed('T03','synthetic-subject-0001')
        assert again['replayed'] and again['record_id']==math['record_id'] and again['feedback']['subject']=='数学' and dump(app)==before
        assert fed('T03','synthetic-subject-0004')['feedback']['subject']=='语文'
        focus('T03','综合')
        assert fed('T03','synthetic-subject-0005')['feedback']['subject']==''
        focus('T03','')
        assert card('T03')['subject_basis']=='own_words' and fed('T03','synthetic-subject-0006')['feedback']['subject']=='数学'
        # Unknown and no-course items are never guessed (not from file names either); a joint item is one record.
        named=upload('数学作业.txt',b'synthetic named file')
        assert card('T01')['subject_state']=='unknown' and fed('T01','synthetic-subject-0007',attachments=[named])['feedback']['subject']==''
        assert card('T04')['subject_state']=='general' and fed('T04','synthetic-subject-0008')['feedback']['subject']==''
        joint=fed('T06','synthetic-subject-0009')
        assert joint['feedback']['subject']=='数学·科学' and joint['task']['feedback_ids']==[joint['record_id']]
        # An explicit request subject, even empty, is the caller's own; correcting a stored record keeps its saved subject.
        assert fed('T03','synthetic-subject-0010',subject='英语')['feedback']['subject']=='英语'
        old=fed('T03','synthetic-subject-0011',subject='')
        fixed=app.save_task_feedback(dict(task_id='T03',child='示例甲',record_id=old['record_id'],expected_created=old['feedback']['created'],note='虚构更正'))
        assert fixed['feedback']['subject']=='' and fixed['feedback']['note']=='虚构更正'
        # Each child keeps their own task's subject; another child's task is still refused.
        assert fed('T05','synthetic-subject-0012',child='示例乙')['feedback']['subject']=='科学'
        refused(app,dict(task_id='T03',child='示例乙',day='2026-09-21',request_key='synthetic-subject-0013',note='虚构'),'record_task_mismatch',409)

        # Ordinary task and record paths keep working.
        app.save_task(dict(id='T02',status='已完成',note=app.TASK_CHECK_NOTE))
        try: app.save_record(dict(child='示例乙',day='2026-09-20',category='学习进展',title='虚构跨孩',source='事项:T01'))
        except app.RecordError as error: assert error.code=='record_task_mismatch'
        else: raise AssertionError('cross-child record accepted')

print('PASS: task-linked media-only feedback, retry, correction history, validation, atomic explicit completion, no reopen')

# 2026-12-02 concurrency (fictional only): the original snapshot's read transaction (BEGIN + SELECT), entered by a separate
# thread and held before the request, must not turn a parent's feedback save over real loopback HTTP into a 500; the same
# request key then replays exactly one row. WAL is used only on a SQLite with the WAL-reset fix; backups stay sidecar-free.
import sqlite3, threading, time, urllib.error, urllib.request, zipfile
from contextlib import closing
import family_backup
for version,expected in [((3,54,0),True),((3,52,0),True),((3,51,3),True),((3,51,2),False),((3,51,0),False),((3,50,7),True),
                         ((3,50,6),False),((3,45,0),False),((3,44,6),True),((3,44,5),False),((3,43,9),False)]:
    assert app.family_llm.wal_safe_sqlite(version) is expected,(version,expected)

def settle(before):
    # Cleanup only, bounded: threading lists a thread while it is still being started (no ident yet) and join() then raises,
    # so such a thread is waited for, never joined early nor counted as finished.
    deadline=time.monotonic()+20
    while True:
        pending=[t for t in set(threading.enumerate())-before if t is not threading.current_thread() and t.name!='synthetic-server']
        if not pending: return
        assert time.monotonic()<deadline,('background threads still running',[t.name for t in pending])
        for thread in pending:
            try: thread.join(max(0.01,deadline-time.monotonic()))
            except RuntimeError: time.sleep(0.01)

with tempfile.TemporaryDirectory(prefix='synthetic-task-feedback-wal-') as folder:
    root=Path(folder).resolve(); data=root/'private'; data.mkdir(); started=set(threading.enumerate())
    with patch.multiple(app, ROOT=root, DATA=data, DB=data/'family.sqlite3'), \
         patch.object(app.family_llm,'_chat_json',side_effect=AssertionError('model/network forbidden')) as model:
        (root/'家庭运行规则.md').write_text('| child-1 | 示例甲 | 男 | 10岁 | 四年级 |\n')
        (root/'跟踪台账.md').write_text('| T01 | 示例甲 | 虚构跟读 | 本周 | 待跟进 | 虚构学校通知 | 虚构要求 |\n')
        def journal(path=None):
            with closing(sqlite3.connect(path or app.DB)) as c: return c.execute('PRAGMA journal_mode').fetchone()[0]
        def rows(key,path=None):
            with closing(sqlite3.connect(path or app.DB)) as c:
                return c.execute('SELECT count(*) FROM records WHERE request_key=?',(key,)).fetchone()[0]
        import family_agent, family_cleanup_pending
        unsafe=patch.object(app.family_llm,'wal_safe_sqlite',lambda version=None:False); real_safe=app.family_llm.wal_safe_sqlite()
        def raw_dump():
            with closing(sqlite3.connect(app.DB)) as c: return list(c.iterdump())
        def synchronous(c):
            try: return c.execute('PRAGMA synchronous').fetchone()[0]
            finally: c.close()
        # An unfixed SQLite (mocked gate; only the real fixed SQLite ever creates WAL here) writes in the rollback journal and
        # keeps no per-path cache: once another connection has switched the same file to WAL and still reads it, every writer
        # (app, Agent round, pending cleanup, usage ledger) refuses and no row changes.
        with unsafe:
            app.snapshot()
            app.save_task_feedback(dict(task_id='T01',child='示例甲',day='2026-12-01',request_key='synthetic-wal-old-0001',note='虚构旧反馈'))
            settle(started)
            assert journal()=='delete' and rows('synthetic-wal-old-0001')==1
            if real_safe:
                round_open=family_agent._round_connect(app.connect); round_open().close()
                holder=sqlite3.connect(app.DB); assert holder.execute('PRAGMA journal_mode=WAL').fetchone()[0]=='wal'
                holder.execute('BEGIN'); holder.execute('SELECT count(*) FROM records').fetchone(); before=raw_dump()
                for name,open_writer in [('app.connect',app.connect),('Agent round',round_open),
                                         ('pending cleanup',lambda:family_cleanup_pending._connect(app.DB))]:
                    try: open_writer().close()
                    except sqlite3.OperationalError as error: assert 'WAL-reset' in str(error),(name,error)
                    else: raise AssertionError(name+' opened a WAL file on an unfixed SQLite')
                try: app.family_llm._ledger_start(data,'synthetic-task','synthetic-model','synthetic-protocol')
                except app.family_llm.LLMDraftError: pass
                else: raise AssertionError('the usage ledger wrote a WAL file on an unfixed SQLite')
                family_cleanup_pending._connect(app.DB,read_only=True).close()
                assert raw_dump()==before and rows('synthetic-wal-old-0001')==1
                holder.rollback(); holder.close()
                app.connect().close()  # alone again: the unfixed SQLite returns the file to its rollback journal
                assert journal()=='delete' and raw_dump()==before
        if real_safe:
            # A fixed SQLite (no per-path cache) puts the same file into WAL on the next connection and keeps every row.
            app.connect().close(); assert journal()=='wal' and raw_dump()==before
            # Each writer connection is synchronous=FULL: app, the Agent round's own connection, pending cleanup, the ledger.
            assert synchronous(app.connect())==2
            round_open=family_agent._round_connect(app.connect); round_open().close(); raw=round_open()
            assert type(raw) is sqlite3.Connection and synchronous(raw)==2
            assert synchronous(family_cleanup_pending._connect(app.DB))==2
            ro=family_cleanup_pending._connect(app.DB,read_only=True)
            try: ro.execute("INSERT INTO records(child) VALUES ('synthetic')")
            except sqlite3.OperationalError as error: assert 'readonly' in str(error),error
            else: raise AssertionError('the read-only cleanup connection wrote')
            finally: ro.close()
            seen=[]; durable=app.family_llm.durable_sqlite
            def spy(connection,enter_wal=False):
                connection=durable(connection,enter_wal)
                seen.append((enter_wal,connection.execute('PRAGMA journal_mode').fetchone()[0],connection.execute('PRAGMA synchronous').fetchone()[0]))
                return connection
            with patch.object(app.family_llm,'durable_sqlite',spy):
                handle=app.family_llm._ledger_start(data,'synthetic-task','synthetic-model','synthetic-protocol')
                app.family_llm._ledger_finish(handle,'synthetic-done',1,(0,0,0))
            assert handle and seen==[(False,'wal',2),(False,'wal',2)],seen
            # The same path given another database file (a restored copy, new inode) still enters WAL and keeps its rows. As in a
            # stopped-writer swap, SQLite itself first returns the live file to DELETE: it removes its own -wal (this build keeps
            # an emptied persistent -wal while in WAL), so no WAL frame can meet the new file; no sidecar is deleted by hand.
            replacement=data/'synthetic-replacement.sqlite3'
            with closing(sqlite3.connect(app.DB)) as source, closing(sqlite3.connect(replacement)) as target:
                source.backup(target); target.execute('PRAGMA journal_mode=DELETE')
            with closing(sqlite3.connect(app.DB)) as alone: assert alone.execute('PRAGMA journal_mode=DELETE').fetchone()[0]=='delete'
            before=raw_dump(); inode=os.stat(app.DB).st_ino
            assert not os.path.exists(str(app.DB)+'-wal'),'SQLite removes its own WAL when it leaves WAL alone'
            os.replace(replacement,app.DB); assert os.stat(app.DB).st_ino!=inode and journal()=='delete'
            app.connect().close(); assert journal()=='wal' and raw_dump()==before
            held=threading.Event(); release=threading.Event(); outcome=[]; real_tasks=app.tasks
            def tasks(c=None):
                if threading.current_thread().name=='synthetic-snapshot-reader' and not held.is_set():
                    assert c is not None and c.in_transaction,'the snapshot reads inside its own BEGIN'
                    c.execute('SELECT count(*) FROM records').fetchone(); held.set()
                    assert release.wait(9),'bounded reader barrier expired'
                return real_tasks(c)
            def read():
                try: outcome.append(app.snapshot())
                except BaseException as error: outcome.append(error)
            server=app.ThreadingHTTPServer(('127.0.0.1',0),app.Handler)
            serving=threading.Thread(target=server.serve_forever,name='synthetic-server',daemon=True); serving.start()
            opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            def post(body):
                request=urllib.request.Request('http://127.0.0.1:%d/api/task/feedback'%server.server_address[1],data=json.dumps(body).encode(),
                                               headers={'Content-Type':'application/json','X-Family-Token':app.TOKEN},method='POST')
                begun=time.monotonic()
                try:
                    with opener.open(request,timeout=30) as response: return response.status,json.loads(response.read()),time.monotonic()-begun
                except urllib.error.HTTPError as error: return error.code,json.loads(error.read() or b'{}'),time.monotonic()-begun
            body=dict(task_id='T01',child='示例甲',day='2026-12-02',request_key='synthetic-wal-reader-0001',note='虚构反馈：跟读已完成，家长听过。')
            try:
                with patch.object(app,'tasks',tasks), patch.object(app.Handler,'authorize_request',lambda self:True):
                    reader=threading.Thread(target=read,name='synthetic-snapshot-reader',daemon=True); reader.start()
                    assert held.wait(5),'the reader never held its snapshot read transaction'
                    status,saved,seconds=post(body)
                    assert reader.is_alive() and not release.is_set(),'the request must run while the reader still holds its read'
                    assert status==200 and saved['ok'] and not saved['replayed'] and seconds<3,(status,saved.get('error'),seconds)
                    assert rows(body['request_key'])==1
                    replay_status,again,replay_seconds=post(body)
                    assert replay_status==200 and again['replayed'] and again['record_id']==saved['record_id'],(replay_status,again.get('error'))
                    assert rows(body['request_key'])==1 and reader.is_alive()
                    release.set(); reader.join(10)
                    assert not reader.is_alive() and isinstance(outcome[0],dict),outcome
            finally:
                release.set(); server.shutdown(); server.server_close()
            settle(started)
            print(json.dumps(dict(held_reader_save=status,seconds=round(seconds,3),replay=replay_status,replay_seconds=round(replay_seconds,3),
                                  rows=rows(body['request_key']),journal=journal(),sqlite=sqlite3.sqlite_version)))
        else: print('SKIP: SQLite',sqlite3.sqlite_version,'lacks the WAL-reset fix; the rollback journal is kept and the long-reader case is not claimed')
        # The archive is the backup API's consistent copy in the rollback journal: no -wal/-shm, every live row restored.
        archive=data/'backups'/'synthetic-wal.zip'; family_backup.create(root,archive)
        names=zipfile.ZipFile(archive).namelist()
        assert not any(n.endswith(('-wal','-shm','-journal')) for n in names),names
        restored=root/'restored-copy'; family_backup.restore(archive,restored); copy=restored/family_backup.DATABASE
        assert journal(copy)=='delete' and rows('synthetic-wal-old-0001',copy)==1
        assert not app.family_llm.wal_safe_sqlite() or rows('synthetic-wal-reader-0001',copy)==1
        with closing(sqlite3.connect(app.DB)) as live, closing(sqlite3.connect(copy)) as back:
            for (table,) in live.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'print%' AND name NOT LIKE 'study%'"):
                assert list(live.execute('SELECT * FROM "%s" ORDER BY 1'%table))==list(back.execute('SELECT * FROM "%s" ORDER BY 1'%table)),table
        assert journal()==('wal' if app.family_llm.wal_safe_sqlite() else 'delete') and model.call_count==0
        settle(started)

print('PASS: WAL gate, existing rollback database kept, held snapshot reader vs real loopback save and exactly-once replay, sidecar-free backup restore')
