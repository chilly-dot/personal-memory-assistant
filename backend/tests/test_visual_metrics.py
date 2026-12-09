import unittest
from PIL import Image,ImageDraw
from scripts.visual_metrics import difference

class VisualMetricTests(unittest.TestCase):
    def image(self,x=10,color='red'):
        image=Image.new('RGB',(100,100),'white');ImageDraw.Draw(image).rectangle((x,10,x+40,50),fill=color);return image

    def test_equal_and_minor_edge_rendering(self):
        self.assertEqual(difference(self.image(),self.image())[0],0)
        self.assertLess(difference(self.image(),self.image(x=11))[0],.025)

    def test_large_layout_change_is_rejected(self):
        self.assertGreater(difference(self.image(),self.image(x=50))[0],.025)

    def test_channel_color_change_is_rejected(self):
        self.assertGreater(difference(self.image(),self.image(color='blue'))[0],.025)

    def test_different_sized_images_cannot_pass(self):
        with self.assertRaises(ValueError):difference(self.image(),Image.new('RGB',(99,100)))
