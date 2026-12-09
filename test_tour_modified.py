"""The library exposes actual study modification time, independently of creation."""
import json,os,tempfile,unittest
from pathlib import Path
from system_tour_index import TourIndex

class ModifiedTests(unittest.TestCase):
    def test_report_update_is_reflected_in_library_sort_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)/'run/system_ops/0123456789ab/123456789abc';folder.mkdir(parents=True)
            for name,value in [('status',dict(state='finished',started_unix=100)),('source_candidate',dict(id='0123456789ab')),('request',{}),('report',dict(count=54))]:
                p=folder/(name+'.json');p.write_text(json.dumps(value));os.utime(p,(200,200))
            os.utime(folder/'report.json',(300,300))
            index=TourIndex(tmp);index.refresh();row=index.by_id['0123456789ab'][0]
            self.assertEqual(row['started_unix'],100);self.assertEqual(row['modified_unix'],300);self.assertEqual(row['flybys'],54)

if __name__=='__main__':unittest.main()
