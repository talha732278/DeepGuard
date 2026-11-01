import { heatmapUrl } from './dashboardHelpers';

test('prefixes a signed /files/ link with the API origin and keeps its signature', () => {
  expect(heatmapUrl('/files/heatmap_a.jpg?exp=123&sig=abc')).toMatch(/^https?:\/\/.+\/files\/heatmap_a\.jpg\?exp=123&sig=abc$/);
});

test('returns null when there is no image', () => {
  expect(heatmapUrl(null)).toBeNull();
  expect(heatmapUrl(undefined)).toBeNull();
});

test('never points at the removed public /uploads folder', () => {
  expect(heatmapUrl('uploads/heatmap_a.jpg')).not.toContain('/uploads/');
});
