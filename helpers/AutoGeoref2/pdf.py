import math
from collections import Counter

import pymupdf


class PDF:
  def __init__(self, source):
    self.document = (
        source if isinstance(source, pymupdf.Document) else pymupdf.open(source)
    )
    self.page = self.document[0]
    self._documents = [self.document]

  def get_dominant_direction(self):
    text_dict = self.page.get_text("dict")
    directions = []

    for block in text_dict.get("blocks", []):
      if block["type"] != 0:
        continue
      for line in block.get("lines", []):
        dx, dy = round(line["dir"][0]), round(line["dir"][1])
        char_count = sum(len(span["text"]) for span in line.get("spans", []))
        directions.extend([(dx, dy)] * char_count)

    if not directions:
      return None

    return Counter(directions).most_common(1)[0][0]

  def get_text_angles(self):
    dominant_dir = self.get_dominant_direction()
    if dominant_dir is None:
      return None

    dx, dy = dominant_dir
    raw_angle = math.degrees(math.atan2(dy, dx)) % 360
    visual_angle = (raw_angle + self.page.rotation) % 360
    return raw_angle, visual_angle

  def get_content_rotation(self, angles):
    if angles is None:
      return (-self.page.rotation) % 360
    _, visual_angle = angles
    return (visual_angle - self.page.rotation) % 360

  def create_upright_page(self, rotation):
    if rotation not in (0, 90, 180, 270):
      raise ValueError(f"Unsupported page rotation: {rotation}")

    cropbox = self.page.cropbox
    if rotation in (90, 270):
      width, height = cropbox.height, cropbox.width
    else:
      width, height = cropbox.width, cropbox.height

    upright_document = pymupdf.open()
    upright_page = upright_document.new_page(width=width, height=height)
    self.document.bake(annots=True, widgets=False)
    source_rotation = self.page.rotation
    self.page.set_rotation(0)
    try:
      upright_page.show_pdf_page(
          upright_page.rect, self.document, self.page.number, rotate=rotation
      )
    finally:
      self.page.set_rotation(source_rotation)
    upright_page.set_rotation(0)
    upright_document.set_metadata(self.document.metadata)
    return upright_document

  def normalize_orientation(self):
    angles = self.get_text_angles()
    content_rotation = int(round(self.get_content_rotation(angles))) % 360
    rotation = (
        int(round(angles[1])) % 360
        if angles is not None
        else content_rotation
    )

    if rotation == 0:
      return self.page, 0

    normalized_document = self.create_upright_page(content_rotation)
    self._documents.append(normalized_document)
    self.document = normalized_document
    self.page = normalized_document[0]
    return self.page, rotation

  def close(self):
    for document in self._documents:
      document.close()
    self._documents.clear()
