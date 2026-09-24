import { Check } from 'lucide-react';
import { PASSWORD_RULES } from '../utils/passwordRules';

function PasswordChecklist({ password }) {
  return (
    <ul className="password-checklist">
      {PASSWORD_RULES.map((rule) => {
        const passed = rule.test(password);
        return (
          <li key={rule.key} className={passed ? 'password-check-passed' : ''}>
            <span className="password-check-icon">{passed && <Check size={9} strokeWidth={3} />}</span>
            {rule.label}
          </li>
        );
      })}
    </ul>
  );
}

export default PasswordChecklist;
