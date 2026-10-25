import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Transparency from './Transparency';
import { getModelTransparency } from '../api';

jest.mock('../api', () => ({
  getModelTransparency: jest.fn(),
}));

beforeEach(() => {
  getModelTransparency.mockReset();
  getModelTransparency.mockResolvedValue({ data: null });
  localStorage.clear();
});

function renderTransparency() {
  return render(
    <MemoryRouter>
      <Transparency />
    </MemoryRouter>
  );
}

test('links back to the public home page when logged out', () => {
  renderTransparency();
  const back = screen.getByText(/back home/i).closest('a');
  expect(back).toHaveAttribute('href', '/');
});

test('links back to the dashboard instead when logged in, since that\'s where the sidebar reaches this page from', () => {
  localStorage.setItem('token', 'fake-token');
  renderTransparency();
  const back = screen.getByText(/back to dashboard/i).closest('a');
  expect(back).toHaveAttribute('href', '/dashboard');
});

test('shows a "Fakes caught" column only for the model that has real catch-rate data', async () => {
  getModelTransparency.mockResolvedValue({
    data: {
      in_distribution: {
        image_model: { label: 'AI-generated image detector', accuracy_pct: 91.68, roc_auc: 0.9744, n: 6000, status: 'CLEAN' },
      },
      df26_cross_generator: {
        description: 'test',
        models: {
          deepfake_faceswap: {
            label: 'Deepfake/face-swap model',
            per_generator: { 'Veo_3.1': { n_real: 271, n_fake: 200, accuracy_pct: 55.84, roc_auc_pct: 29.07 } },
            macro_avg_accuracy_pct: 52.54, macro_avg_roc_auc_pct: 46.69,
          },
          ai_generated_video: {
            label: 'AI-generated-video model',
            per_generator: { 'Veo_3.1': { n_real: 271, n_fake: 200, accuracy_pct: 85.77, roc_auc_pct: 93.32, fake_caught_pct: 76.0 } },
            macro_avg_accuracy_pct: 67.68, macro_avg_roc_auc_pct: 74.57,
          },
        },
      },
    },
  });

  renderTransparency();

  await screen.findByText('AI-generated-video model');
  const tables = document.querySelectorAll('.transparency-table-block table');
  const [faceswapTable, aiVideoTable] = tables;

  expect(faceswapTable.textContent).not.toMatch(/fakes caught/i);
  expect(aiVideoTable.textContent).toMatch(/fakes caught/i);
  expect(aiVideoTable.textContent).toContain('76.00%');
});
