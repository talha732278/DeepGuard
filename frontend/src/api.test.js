import axios from 'axios';
import { getErrorMessage, factCheck, getRecentFactChecks, API_URL } from './api';

jest.mock('axios');

describe('getErrorMessage', () => {
  test('extracts the backend detail message from an axios error response', () => {
    const err = { response: { data: { detail: 'This doesn\'t look like a valid video file.' } } };
    expect(getErrorMessage(err)).toBe('This doesn\'t look like a valid video file.');
  });

  test('falls back to the default message when there is no response detail', () => {
    const err = { message: 'Network Error' };
    expect(getErrorMessage(err, 'Analysis failed. Please try again.')).toBe('Analysis failed. Please try again.');
  });

  test('falls back to the generic default when none is provided', () => {
    const err = {};
    expect(getErrorMessage(err)).toBe('Something went wrong. Please try again.');
  });

  test('joins FastAPI validation-error detail (a list of {msg} objects) instead of crashing', () => {
    const err = {
      response: {
        data: {
          detail: [
            { loc: ['body', 'email'], msg: 'field required', type: 'value_error.missing' },
            { loc: ['body', 'password'], msg: 'field required', type: 'value_error.missing' },
          ],
        },
      },
    };
    expect(getErrorMessage(err)).toBe('field required, field required');
  });

  test('falls back to the default message when detail is a list with no usable msg fields', () => {
    const err = { response: { data: { detail: [{}] } } };
    expect(getErrorMessage(err, 'Invalid email or password')).toBe('Invalid email or password');
  });
});

describe('factCheck', () => {
  it('posts a multipart form with the claim and optional upload_id/file', async () => {
    axios.post.mockResolvedValueOnce({ data: { id: 1, verdict: 'SUPPORTED' } });
    localStorage.setItem('token', 'test-token');

    const result = await factCheck('the sky is blue', 42, null);

    expect(axios.post).toHaveBeenCalledWith(
      `${API_URL}/fact-check`,
      expect.any(FormData),
      expect.objectContaining({ headers: expect.objectContaining({ Authorization: 'Bearer test-token' }) }),
    );
    expect(result.data.verdict).toBe('SUPPORTED');
  });
});

describe('getRecentFactChecks', () => {
  it("gets the current user's standalone fact-check history", async () => {
    axios.get.mockResolvedValueOnce({ data: [{ id: 1, claim: 'x', verdict: 'SUPPORTED' }] });
    localStorage.setItem('token', 'test-token');

    const result = await getRecentFactChecks();

    expect(axios.get).toHaveBeenCalledWith(
      `${API_URL}/fact-checks/recent`,
      expect.objectContaining({ headers: expect.objectContaining({ Authorization: 'Bearer test-token' }) }),
    );
    expect(result.data).toHaveLength(1);
  });
});
