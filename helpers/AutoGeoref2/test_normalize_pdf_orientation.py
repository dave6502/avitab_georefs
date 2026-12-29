#!/usr/bin/env python3

import argparse
import glob
import hashlib
import math
import os
import statistics
import shutil

import pymupdf
from PIL import Image, ImageChops, ImageEnhance, ImageFilter

from pdf import PDF


RENDER_DPI = 200
MAX_DIFF_SCORE = 0.0025


def render_page(page):
  scale = RENDER_DPI / 72
  pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
  return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)


def compare_orientation_images(expected_image, upright_image):
  actual_image = upright_image
  width = max(expected_image.width, actual_image.width)
  height = max(expected_image.height, actual_image.height)

  def center_on_white(image):
    canvas = Image.new("RGB", (width, height), "white")
    canvas.paste(image, ((width - image.width) // 2, (height - image.height) // 2))
    return canvas

  expected_image = center_on_white(expected_image)
  actual_image = center_on_white(actual_image)
  difference = ImageChops.difference(expected_image, actual_image)
  diff_image = ImageEnhance.Brightness(difference).enhance(4)

  white = Image.new("RGB", (width, height), "white")
  expected_ink = ImageChops.difference(expected_image, white).convert("L").point(
      lambda value: 255 if value > 24 else 0
  )
  actual_ink = ImageChops.difference(actual_image, white).convert("L").point(
      lambda value: 255 if value > 24 else 0
  )
  expected_ink = expected_ink.filter(ImageFilter.MaxFilter(3))
  actual_ink = actual_ink.filter(ImageFilter.MaxFilter(3))
  overlap = ImageChops.multiply(expected_ink, actual_ink).histogram()[255]
  expected_pixels = expected_ink.histogram()[255]
  actual_pixels = actual_ink.histogram()[255]
  similarity = (
      2 * overlap / (expected_pixels + actual_pixels)
      if expected_pixels + actual_pixels
      else 1
  )
  return 1 - similarity, diff_image, expected_image, actual_image


def get_debug_basename(filename):
  base_name = os.path.splitext(os.path.basename(filename))[0]
  parent = os.path.dirname(os.path.abspath(filename))
  if parent == os.path.abspath(os.getcwd()):
    return base_name
  path_hash = hashlib.sha256(os.path.abspath(filename).encode("utf-8")).hexdigest()[:8]
  return f"{base_name}_{path_hash}"


def run_synthetic_tests():
  document = pymupdf.open()
  document.new_page(width=400, height=300)
  pdf = PDF(document)
  blank_page = pdf.page
  normalized_page, rotation = pdf.normalize_orientation()
  assert normalized_page is blank_page and rotation == 0
  pdf.close()

  document = pymupdf.open()
  page = document.new_page(width=400, height=300)
  page.insert_text((100, 100), "ROTATED TEXT", rotate=90)
  page.add_stamp_annot(pymupdf.Rect(20, 20, 180, 60), stamp=0)
  pdf = PDF(document)
  angles = pdf.get_text_angles()
  content_rotation = int(round(pdf.get_content_rotation(angles))) % 360
  page.set_rotation((-content_rotation) % 360)
  expected_image = render_page(page)
  page.set_rotation(0)
  normalized_page, rotation = pdf.normalize_orientation()
  assert rotation == 270
  diff_score, _, _, _ = compare_orientation_images(
      expected_image, render_page(normalized_page)
  )
  assert diff_score <= MAX_DIFF_SCORE, (
      f"stamp annotation was not preserved: {diff_score:.2%}"
  )
  pdf.close()

  directions = (
      (0, (1, 0), 0),
      (90, (0, -1), 270),
      (180, (-1, 0), 180),
      (270, (0, 1), 90),
  )
  page_rotations = (0, 90, 180, 270)

  for page_rotation in page_rotations:
    for text_rotation, expected_direction, direction_angle in directions:
      name = f"page {page_rotation}, text {expected_direction}"
      expected_rotation = (direction_angle + page_rotation) % 360
      document = pymupdf.open()
      document.new_page(width=400, height=300)
      pdf = PDF(document)
      page = pdf.page
      page.insert_text((100, 100), name, rotate=text_rotation)
      page.set_rotation(page_rotation)
      assert pdf.get_dominant_direction() == expected_direction, name
      normalized_page, rotation = pdf.normalize_orientation()
      assert rotation == expected_rotation, (name, rotation, expected_rotation)
      assert (normalized_page is page) == (expected_rotation == 0), name
      assert pdf.page is normalized_page, name
      if expected_rotation:
        assert pdf.get_dominant_direction() == (1, 0), name
        assert normalized_page.rotation == 0, name
      print(f"synthetic: {name}: rotation={rotation}")
      pdf.close()


def find_pdfs(path):
  if os.path.isfile(path):
    return [path]

  debug_dir = os.path.abspath(os.path.join(os.getcwd(), "debug"))
  return [
      filename for filename in glob.glob(
          os.path.join(path, "**", "*.pdf"), recursive=True
      )
      if not os.path.splitext(filename)[0].endswith("_upright")
      and os.path.commonpath((debug_dir, os.path.abspath(filename))) != debug_dir
  ]


def inspect_pdf(filename, write_debug=False, quiet_no_rotate=False):
  pdf = None
  diff_score = None
  try:
    pdf = PDF(filename)
    page = pdf.page
    angles = pdf.get_text_angles()
    original_rotation = page.rotation
    direction = pdf.get_dominant_direction()
    content_rotation = int(round(pdf.get_content_rotation(angles))) % 360
    normalized_page, rotation = pdf.normalize_orientation()

    if normalized_page is page:
      operation = "no-rotate"
      status = "no-rotate"
    else:
      try:
        page.set_rotation((-content_rotation) % 360)
        expected_image = render_page(page)
      finally:
        page.set_rotation(original_rotation)
      upright_image = render_page(normalized_page)
      (
          diff_score,
          diff_image,
          expected_image,
          aligned_upright_image,
      ) = compare_orientation_images(
          expected_image,
          upright_image,
      )
      operation = f"rotate {rotation}° CCW"
      status = "pass" if diff_score <= MAX_DIFF_SCORE else "fail"

      if write_debug:
        output_dir = os.path.join(os.getcwd(), "debug")
        os.makedirs(output_dir, exist_ok=True)
        base_name = get_debug_basename(filename)
        shutil.copy2(filename, os.path.join(output_dir, f"{base_name}.pdf"))
        normalized_page.parent.save(
            os.path.join(output_dir, f"{base_name}_upright.pdf")
        )
        expected_image.save(os.path.join(output_dir, f"{base_name}_original.png"))
        aligned_upright_image.save(
          os.path.join(output_dir, f"{base_name}_upright.png")
        )
        diff_image.save(os.path.join(output_dir, f"{base_name}_diff.png"))

    score = f"{diff_score:.1%}" if diff_score is not None else "not-run"
    if status != "no-rotate" or not quiet_no_rotate:
      print(
        f"{filename} rot={original_rotation} dir={direction} "
        f"op={operation} diff={score} status={status}"
      )
    return {"status": status, "diff_score": diff_score}
  except Exception as error:
    print(f"{filename} status=fail error={error}")
    return {"status": "fail", "diff_score": diff_score}
  finally:
    if pdf is not None:
      pdf.close()


def print_summary(results):
  counts = {
      status: sum(result["status"] == status for result in results)
      for status in ("pass", "fail", "no-rotate")
  }
  scores = [
      result["diff_score"]
      for result in results
      if result["diff_score"] is not None
  ]
  print(
      f"Summary: total={len(results)} pass={counts['pass']} "
      f"fail={counts['fail']} no-rotate={counts['no-rotate']}"
  )
  if scores:
    print(
        f"Rotated diff scores (n={len(scores)}, threshold={MAX_DIFF_SCORE:.1%}): "
        f"mean={statistics.fmean(scores):.2%} "
        f"median={statistics.median(scores):.2%} "
        f"min={min(scores):.2%} max={max(scores):.2%}"
    )
  else:
    print("Rotated diff scores: none")


def main():
  parser = argparse.ArgumentParser(
      description="Run synthetic orientation checks and inspect PDF pages."
  )
  parser.add_argument(
      "path",
      nargs="?",
      default=".",
      help="PDF file or directory to scan (default: current directory)",
  )
  parser.add_argument(
      "--debug",
      action="store_true",
      help="Write input copies and normalized PDFs to ./debug",
  )
  parser.add_argument(
      "--quiet-no-rotate",
      action="store_true",
      help="Suppress per-file output for PDFs that need no rotation",
  )
  args = parser.parse_args()

  if not os.path.exists(args.path):
    parser.error(f"path does not exist: {args.path}")

  run_synthetic_tests()
  results = [
      inspect_pdf(
        filename,
        write_debug=args.debug,
        quiet_no_rotate=args.quiet_no_rotate,
      )
      for filename in find_pdfs(args.path)
  ]
  print_summary(results)


if __name__ == "__main__":
  main()