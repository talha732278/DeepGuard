import { render, screen, fireEvent } from '@testing-library/react';
import PasswordInput from './PasswordInput';

test('masks the password by default', () => {
  render(<PasswordInput placeholder="Password" value="secret123" onChange={() => {}} />);
  expect(screen.getByPlaceholderText('Password')).toHaveAttribute('type', 'password');
});

test('clicking the toggle reveals the password as plain text, then re-hides it', () => {
  render(<PasswordInput placeholder="Password" value="secret123" onChange={() => {}} />);
  const toggle = screen.getByRole('button', { name: /show password/i });

  fireEvent.click(toggle);
  expect(screen.getByPlaceholderText('Password')).toHaveAttribute('type', 'text');
  expect(screen.getByRole('button', { name: /hide password/i })).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: /hide password/i }));
  expect(screen.getByPlaceholderText('Password')).toHaveAttribute('type', 'password');
});

test('the toggle button does not submit the surrounding form', () => {
  render(<PasswordInput placeholder="Password" value="secret123" onChange={() => {}} />);
  expect(screen.getByRole('button', { name: /show password/i })).toHaveAttribute('type', 'button');
});

test('forwards required and value/onChange through to the real input', () => {
  const onChange = jest.fn();
  render(<PasswordInput placeholder="Password" value="abc" onChange={onChange} required />);
  const input = screen.getByPlaceholderText('Password');
  expect(input).toBeRequired();
  expect(input).toHaveValue('abc');

  fireEvent.change(input, { target: { value: 'abcd' } });
  expect(onChange).toHaveBeenCalled();
});
