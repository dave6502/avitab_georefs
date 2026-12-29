
def is_overlapped(r1, r2):
    if r1.x0 > r2.x1 or r2.x0 > r1.x1 or r1.y0 > r2.y1 or r2.y0 > r1.y1:
        return False
    r1_area = (r1.x1 - r1.x0) * (r1.y1 - r1.y0)
    r2_area = (r2.x1 - r2.x0) * (r2.y1 - r2.y0)
    x_overlap = min(r1.x1, r1.x1) - max(r1.x0, r1.x0);
    y_overlap = min(r1.y1, r2.y1) - max(r1.y0, r2.y0);
    overlapped_area = x_overlap * y_overlap;
    return (100 * overlapped_area / r1_area) > 95
    
def is_lat(annot):
    return "N" in annot or "S" in annot
    
def remove_outliers(annot_rect_list):
    annot_dict = dict()
    for (annot, rect) in annot_rect_list:
        if annot not in annot_dict:
            annot_dict[annot] = [rect]
        else:
            annot_dict[annot].append(rect)
           
    result = []     
    for annot in annot_dict:
        rect_list = annot_dict[annot]
        if len(rect_list) > 2:
            best_similarity = math.inf
            for r1 in rect_list:
                for r2 in rect_list:
                    if r1 == r2:
                        continue
                    if is_lat(annot):
                        axis = 1
                    else:
                        axis = 0
                    similarity = abs(r1[axis] - r2[axis])
                    if similarity < best_similarity:
                        best_similarity = similarity
                        rect1 = r1
                        rect2 = r2
            result.append((annot, rect1))
            result.append((annot, rect2))
        else:
            for r in rect_list:
                result.append((annot, r))
       
    return result
    
    
def prioritise_pairs(annot_rect_list):
    annot_hist = {}
    for (annot, rect) in annot_rect_list:
        if annot in annot_hist:
            annot_hist[annot] += 1
        else:
            annot_hist[annot] = 1
        
    # If there's a single entry, and there's a pair of the same lat/lon type, then remove single entry
    single_entries = []
    for annot in annot_hist:
        if annot_hist[annot] == 1:
            single_entries.append(annot)
            
    remove_annot = set()
    for annot_single in single_entries:
        for (annot_pair, rect) in annot_rect_list:
            if is_lat(annot_single) != is_lat(annot_pair) or annot_pair == annot_single:
                continue
            if annot_hist[annot_pair] == 2:
                remove_annot.add(annot_single)
                
    result = []
    for (annot, rect) in annot_rect_list:
        if annot not in remove_annot:
            result.append((annot,rect))
            
    return(result)
        
def prioritise_central(annot_rect_list, page):
    annot_dict = dict()
    for (annot, rect) in annot_rect_list:
        if annot not in annot_dict:
            annot_dict[annot] = [rect]
        else:
            annot_dict[annot].append(rect)
    
    best_lat_score = best_lon_score = math.inf
    for annot in annot_dict:
        rect = annot_dict[annot][0]
        if is_lat(annot):
            centre_score = abs(((rect[1] + rect[3]) / 2) - page.rect.height / 2)
            if centre_score < best_lat_score:
                best_lat_score = centre_score
                best_lat_annot = annot
        else:
            centre_score = abs(((rect[0] + rect[2]) / 2) - page.rect.width / 2)
            if centre_score < best_lon_score:
                best_lon_score = centre_score
                best_lon_annot = annot
    
    result = []
    for rect in annot_dict[best_lon_annot]:
        result.append((best_lon_annot, rect))
    for rect in annot_dict[best_lat_annot]:
        result.append((best_lat_annot, rect))
    return(result)
    
def get_deg_min_text_rects(filename, SAVE_DEBUG_PNGS=False):
    page = fitz.open(filename)[0]
    
    seen_NS = seen_EW = seen_zero = False
    
    deg_min_list = []
    for block in page.get_text_blocks():
        deg_min_matches = re.findall("^[0-9][0-9][0-9]0[NS]", block[4])
        deg_min_matches.extend(re.findall("[^0-9]([0-9][0-9][0-9]0[NS])", block[4]))
        deg_min_matches.extend(re.findall("^[01]?[0-9][0-9] ?[0-9]0[EW]", block[4]))
        deg_min_matches.extend(re.findall("[^0-9]([01]?[0-9][0-9] ?[0-9]0[EW])", block[4]))
        deg_min_matches.extend(re.findall("000 00", block[4]))
        for m in deg_min_matches:
            if "N" in m or "S" in m:
                seen_NS = True
            if "E" in m or "W" in m:
                seen_EW = True
            if "000 00" == m:
                seen_zero = True
            deg_min_list.append(m)

    if not seen_NS:
        raise ValueError("No NS lat annotation, can't georef")
    if not seen_EW and not seen_zero:
        raise ValueError("No EW long annotation, can't georef")

    dm_rects = []
    for deg_min in deg_min_list:
        rects = page.search_for(deg_min)
        for r in rects:
            dm_rects.append((deg_min, r))
            page.draw_rect(r)

    # Filter out duplicate, overlapped, obscured rectangles
    result = []
    i = 0
    while i < len(dm_rects) - 1:
        j = i + 1
        found_overlap = False
        while j < len(dm_rects) and not found_overlap:
            if is_overlapped(dm_rects[i][1], dm_rects[j][1]):
                found_overlap = True
            #print(i, dm_rects[i], j, dm_rects[j], is_overlapped(dm_rects[i][1], dm_rects[j][1]))
            j = j + 1
        if not found_overlap:
            result.append(dm_rects[i])
        i = i + 1
    result.append(dm_rects[-1])

    if SAVE_DEBUG_PNGS:
        pix = page.get_pixmap(dpi=288)  # render page to an image
        pix.save(re.sub(".pdf", "_text_rects.png", filename))

    result = remove_outliers(result)
    result = prioritise_pairs(result)
    result = prioritise_central(result, page)
    
    return result
