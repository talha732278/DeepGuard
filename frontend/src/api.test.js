import { getErrorMessage } from './api';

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
});
