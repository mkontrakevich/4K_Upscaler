const SHA=/^[0-9a-f]{64}$/;
// Shared contract for persistence and API authorization. Padding is not generated content.
export function fullExtentProof(p){
 const c=p?.canvas_review;
 return p?.canvas_policy_version===3&&p.crop_area_fraction===0&&
   Number.isFinite(p.invalid_border_fraction)&&p.invalid_border_fraction>0&&p.invalid_border_fraction<=.45&&
   c?.status==="BACKGROUND_FILLED"&&c.source_extent_preserved===true&&
   c.source_crop_fraction===0&&c.blank_pixels_excluded_from_geometry_QA===true&&c.generative_fill===false&&
   c.background_fraction===p.invalid_border_fraction&&JSON.stringify(c.background_rgb16)==="[32768,32768,32768]"&&
   SHA.test(c.valid_mask_sha256||"")&&Array.isArray(p.homography)&&p.homography.length===3&&
   p.homography.every(r=>Array.isArray(r)&&r.length===3&&r.every(Number.isFinite))&&
   Array.isArray(c.projected_source_corners_norm)&&c.projected_source_corners_norm.length===4&&
   c.projected_source_corners_norm.every(r=>Array.isArray(r)&&r.length===2&&r.every(x=>Number.isFinite(x)&&x>=0&&x<=1));
}
