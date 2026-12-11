import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import Mock, patch
from bs4 import BeautifulSoup
import job_alert as j

TODAY=date(2026,12,8)
NOW=datetime(2026,12,8,20,tzinfo=j.TZ)
URL=j.OEP+'/example'
def soup(s): return BeautifulSoup(s,'html.parser')
def job(**kw):
    v=dict(source='OEP',url=URL,title='Electrical Supervisor',country='Brunei',employer='Example',reference='JC-1',deadline='15 Dec 2026',published='08 Dec 2026')
    v.update(kw); return j.Job(**v)
def state(): return {'version':1,'sources':{'OEP':'2026-12-07'},'seen':[]}

class Tests(unittest.TestCase):
    def test_dates(self):
        self.assertEqual(j.date_value('০৮-১২-২০২৬'),TODAY)
        self.assertEqual(j.date_value('8 December 2026, 4 PM'),TODAY)
        self.assertIsNone(j.date_value('today'))
    def test_urls(self):
        self.assertEqual(j.safe_url(j.OEP,'/job-circulars/x?utm_source=x#x'),j.OEP+'/x')
        self.assertFalse(j.safe_url(j.OEP,'https://www.oep.gov.bd.evil.test/job-circulars/x'))
        self.assertFalse(j.safe_url(j.OEP,'https://user@www.oep.gov.bd/job-circulars/x'))
    def test_index_pagination(self):
        a=soup('<p>Showing 1–1 of 2 circulars</p><a href="/job-circulars/a">Details</a>')
        b=soup('<a href="/job-circulars/b">Details</a>')
        self.assertEqual(len(j.collect_oep_index(Mock(side_effect=[a,b]))),2)
    def test_index_incomplete(self):
        a=soup('<p>Showing 1–1 of 2 circulars</p><a href="/job-circulars/a">Details</a>')
        with self.assertRaises(j.SourceError): j.collect_oep_index(Mock(return_value=a))
    def test_index_empty(self):
        self.assertEqual(j.collect_oep_index(Mock(return_value=soup('<p>No circulars found</p>'))),set())
    def test_oep_detail(self):
        html='''<h1>Electrical Supervisor</h1><div>Country <b>Brunei</b></div><div>Recruiting agency <b>BOESL (RL0147)</b></div><div>Employer <b>Example</b></div><div>Application starts <b>08 Dec 2026, 10:00 AM</b></div><div>Application deadline <b>15 Dec 2026, 04:00 PM</b></div><div>Total vacancies <b>10</b></div><section><h4>Electrical Supervisor</h4><p>Vacancies: 10 (Male 10)</p><p>Monthly salary 1200 BND</p></section><li>আবাসনের ব্যয় কোম্পানি বহন করবে</li><p>Circular No.: JC-2026-RL0147-600020</p>'''
        x=j.parse_oep(soup(html),URL)
        self.assertEqual(x.reference,'JC-2026-RL0147-600020')
        self.assertEqual(x.country,'Brunei'); self.assertEqual(x.vacancies,'10')
        self.assertIn('Monthly salary 1200 BND',x.posts[0]); self.assertTrue(x.terms)
        self.assertIsNone(j.parse_oep(soup(html.replace('BOESL (RL0147)','Other Agency (RL0001)')),URL))
    def test_notice_filters(self):
        html='''<table><tr><td>১</td><td>সরকারিভাবে ব্রুনাইয়ে কর্মী নিয়োগ বিজ্ঞপ্তি</td><td></td><td>০৮-১২-২০২৬</td><td><a href="/pages/notices/abc">দেখুন</a></td></tr><tr><td>২</td><td>ব্রুনাই কর্মী নিয়োগ ইন্টারভিউ</td><td></td><td>০৮-১২-২০২৬</td><td><a href="/pages/notices/def">দেখুন</a></td></tr></table>'''
        self.assertEqual(len(j.notice_rows(soup(html))),1)
    def test_brms_closing_date(self):
        x=j.parse_brms(soup('<h4>Female Factory Worker</h4><h3>Female Factory Worker</h3><p>Closing date: 13/12/2026</p>'),j.BRMS+'jobs/2754')
        self.assertEqual(j.date_value(x.deadline),date(2026,12,13))
    def test_brms_links(self):
        self.assertEqual(j.brms_links(soup('<a href="/jobs/2839">View</a>')), {j.BRMS+'jobs/2839'})
        with self.assertRaises(j.SourceError): j.brms_links(soup('<p>Foreign Recruitment</p>'))
    def test_silent_baseline(self):
        s={'version':1,'sources':{},'seen':[]}
        self.assertEqual(j.select([job()],s,'OEP',TODAY),[])
        self.assertEqual(j.select([job()],s,'OEP',TODAY),[])
    def test_duplicate_refs(self):
        s=state(); a=job(); b=job(url=j.OEP+'/second')
        self.assertEqual(len(j.select([a,b],s,'OEP',TODAY)),1)
        s['seen']=sorted(j.fingerprints(a))
        self.assertEqual(j.select([b],s,'OEP',TODAY),[])
    def test_old_expired_future(self):
        for x in [job(published='2026-12-07'),job(published='2026-12-09'),job(deadline='2026-12-07'),job(expired=True),job(published='',deadline='')]:
            self.assertFalse(j.eligible(x,TODAY))
    def test_undated_new_after_baseline(self):
        x=job(published=''); self.assertEqual(len(j.select([x],state(),'OEP',TODAY)),1)
        self.assertIn('প্রথম শনাক্ত',j.render(x,NOW))
    def test_report(self):
        msg=j.render(job(pdf=URL,posts=['Electrical Supervisor | Monthly salary 1200 BND']),NOW)
        self.assertEqual(msg.count(URL),1); self.assertIn('ক্যারিয়ার-সংশ্লিষ্ট',msg); self.assertLessEqual(len(msg.encode('utf-16-le'))//2,4096)
    def test_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'data'/'history.json'; s=state(); s['seen']=sorted(j.fingerprints(job()))
            j.save_state(s,p); self.assertEqual(j.load_state(p),s)
            p.write_text('broken')
            with self.assertRaises(RuntimeError): j.load_state(p)
    @patch.dict('os.environ',{'TELEGRAM_BOT_TOKEN':'fake','TELEGRAM_CHAT_ID':'fake'})
    @patch('job_alert.requests.post',side_effect=j.requests.Timeout())
    def test_uncertain_delivery(self,post):
        with self.assertRaises(j.DeliveryUncertain): j.send('test')
        self.assertEqual(post.call_count,1)
    @patch('job_alert.send')
    @patch('job_alert.load_state',return_value={'version':1,'sources':{},'seen':[]})
    @patch('job_alert.collect',return_value=[job()])
    @patch('job_alert.save_state')
    def test_first_run_no_send(self,save,collect,load,send):
        self.assertEqual(j.run('live'),0); send.assert_called_once(); self.assertIn("New alerts: 0", send.call_args.args[0]); save.assert_called()
    @patch('job_alert.send')
    @patch('job_alert.load_state',return_value={'version':1,'sources':{},'seen':[]})
    @patch('job_alert.collect',side_effect=j.SourceError('offline'))
    def test_outage(self,collect,load,send):
        self.assertEqual(j.run('live'),1); send.assert_called_once(); self.assertIn("all official sources unavailable", send.call_args.args[0])

    def test_recovered_source_does_not_suppress_new_candidate(self):
        s=state()
        a=job()
        b=job(source='BRMS',url=j.BRMS+'jobs/1')
        pending=j.plan_groups({'OEP':[a],'BRMS':[b]},s,TODAY)
        self.assertEqual(len(pending),1)
        self.assertFalse(set(s['seen']) & pending[0][1])
        self.assertEqual(pending[0][1],j.fingerprints(a)|j.fingerprints(b))
        s['seen']=sorted(pending[0][1])
        self.assertEqual(j.plan_groups({'OEP':[a],'BRMS':[b]},s,TODAY),[])

    def test_future_record_not_poisoned(self):
        s=state()
        a=job(published='2026-12-09')
        self.assertEqual(j.plan_groups({'OEP':[a]},s,TODAY),[])
        self.assertEqual(s['seen'],[])
        self.assertEqual(len(j.plan_groups({'OEP':[a]},s,date(2026,12,9))),1)

    @patch.dict('os.environ',{'REQUIRE_DELIVERY_HISTORY':'1'})
    def test_missing_history_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(RuntimeError): j.load_state(Path(tmp)/'missing.json')



class RecoveryWindowTests(unittest.TestCase):
    @patch.dict("os.environ", {"JOB_RECOVERY_DAYS": "2"})
    def test_bounded_publication_recovery(self):
        from datetime import date, timedelta
        today = date(2026, 12, 10)
        self.assertTrue(j.publication_in_window(today, today))
        self.assertTrue(j.publication_in_window(today - timedelta(days=2), today))
        self.assertFalse(j.publication_in_window(today - timedelta(days=3), today))
        self.assertFalse(j.publication_in_window(today + timedelta(days=1), today))
        self.assertFalse(j.publication_in_window(None, today))

if __name__=='__main__': unittest.main()
