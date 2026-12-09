"""PNG difference with a small, explicit rendering tolerance."""
from PIL import ImageChops,ImageFilter

def difference(before,after):
    before=before.convert('RGB');after=after.convert('RGB')
    if before.size!=after.size:raise ValueError('Screenshot dimensions differ')
    # A two-pixel edge tolerance handles rasterization; layout bounds are tested separately.
    low=before.filter(ImageFilter.MinFilter(5));high=before.filter(ImageFilter.MaxFilter(5))
    delta=ImageChops.lighter(ImageChops.subtract(low,after),ImageChops.subtract(after,high))
    red,green,blue=delta.split()
    mask=ImageChops.lighter(ImageChops.lighter(red,green),blue).point(lambda v:255 if v>35 else 0)
    return sum(mask.histogram()[1:])/(before.width*before.height),delta
