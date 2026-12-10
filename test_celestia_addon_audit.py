import tempfile
import unittest
from pathlib import Path
from tools.audit_celestia_addons import definitions, conflicts, annotate, julian, readable, tokens


class CatalogAuditTests(unittest.TestCase):
    def read(self, folder, name, text):
        p=Path(folder)/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text,encoding='utf-8')
        return definitions(p,Path(name))[0]

    def test_julian_and_quoted_calendar_dates_are_tdb(self):
        for value in ['2451545', '"2000 01 01 12:00:00"', '"2000-01-01T12:00:00"']:
            self.assertEqual(readable(julian(tokens(value)[0])), '2000-01-01 12:00:00 TDB')

    def test_fallback_can_override_another_addons_encounter(self):
        with tempfile.TemporaryDirectory() as folder:
            a=self.read(folder,'A/one.ssc','Modify "Ganymede:Jupiter III" "Sol/Jupiter" { Timeline [ { Ending 2451545 CustomOrbit "ganymede" } { Ending 2451546 EllipticalOrbit { Epoch 2451545 SemiMajorAxis 1070000 } } { CustomOrbit "ganymede" } ] }')
            b=self.read(folder,'B/two.ssc','Replace "Ganymede" "Sol/Jupiter" { CustomOrbit "ganymede" }')
            found=conflicts(a+b)
            self.assertEqual(len(found),1)
            self.assertEqual([(x['start_jd'],x['end_jd']) for x in found[0]['windows']],[(2451545.,2451546.)])

    def test_identical_names_in_different_systems_and_unnamed_parts_do_not_collide(self):
        with tempfile.TemporaryDirectory() as folder:
            a=self.read(folder,'A/a.ssc','SurfaceObject "" "Sol/Earth" { FixedPosition [1 0 0] } "Probe" "Sol/Earth" { FixedPosition [1 0 0] }')
            b=self.read(folder,'B/b.ssc','"Probe" "Sol/Mars" { FixedPosition [2 0 0] }')
            self.assertEqual(len(a),1);self.assertFalse(conflicts(a+b))

    def test_same_sampled_filename_does_not_mean_same_trajectory(self):
        with tempfile.TemporaryDirectory() as folder:
            text='Modify "Callisto" "Sol/Jupiter" { SampledTrajectory { Source "moon.xyzv" } }'
            a=self.read(folder,'A/a.ssc',text);b=self.read(folder,'B/b.ssc',text)
            self.assertEqual(len(conflicts(a+b)),1)

    def test_annotations_preserve_same_line_closing_braces(self):
        text='Modify "Earth" "Sol" { Timeline [ { Ending 2451545 CustomOrbit "earth" } ] }'
        converted=annotate(text)
        self.assertIn('2000-01-01 12:00:00 TDB',converted)
        self.assertEqual([t.raw for t in tokens(text)],[t.raw for t in tokens(converted)])


if __name__=='__main__':unittest.main()
