import unittest
from datetime import datetime, timedelta, timezone
from logic import alerts, status

T=datetime(2026,11,28,12,tzinfo=timezone.utc)
P={'id':'profile-a','ranges':{'illuminance_lux':{'min':300,'max':750}}}

def row(seconds, value=100, delay=0):
    return {'measured_at':T+timedelta(seconds=seconds),
            'received_at':T+timedelta(seconds=seconds+delay),'illuminance_lux':value}

class Rules(unittest.TestCase):
    def test_threshold_and_no_duplicate(self):
        result=alerts([row(i) for i in range(0,601,30)],P,T)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]['triggered_at'],T+timedelta(seconds=300))
    def test_short_deviation(self):
        self.assertEqual(alerts([row(i) for i in range(0,300,30)],P,T),[])
    def test_gap_resets_pending_timer(self):
        self.assertEqual(alerts([row(i) for i in range(0,151,30)]+[row(i) for i in range(240,451,30)],P,T),[])
    def test_recovery_and_second_alert(self):
        rows=[row(i) for i in range(0,331,30)]+[row(360,500)]+[row(i) for i in range(390,721,30)]
        result=alerts(rows,P,T)
        self.assertEqual(len(result),2)
        self.assertEqual(result[0]['resolved_at'],T+timedelta(seconds=360))
    def test_replayed_and_out_of_order_readings(self):
        rows=[row(i,delay=120) for i in range(0,601,30)]
        self.assertEqual(alerts(rows,P,T),[])
        self.assertEqual(alerts([row(90),row(60),row(60),row(120)],P,T),[])
    def test_activation_resets_history(self):
        self.assertEqual(alerts([row(i) for i in range(0,331,30)],P,T+timedelta(seconds=300)),[])
    def test_status(self):
        self.assertEqual(status(None,None,T),'waiting')
        self.assertEqual(status(row(0),T,T+timedelta(seconds=299)),'online')
        self.assertEqual(status(row(0),T,T+timedelta(seconds=300)),'offline')
        self.assertEqual(status(row(0),None,T),'offline')

if __name__=='__main__': unittest.main()
