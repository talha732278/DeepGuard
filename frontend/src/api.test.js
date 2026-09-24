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
