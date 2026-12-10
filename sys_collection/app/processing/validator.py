import math


class Validator:
    @staticmethod
    def validate(value, item: dict) -> tuple[bool, str | None]:
        value_type = item.get("type")
        requirements = item.get("requirements", {})

        if value_type == "boolean":
            if type(value) is not bool:
                return False, "ожидалось логическое значение true или false"
            return True, None

        if value_type == "integer":
            if type(value) is not int:
                return False, "ожидалось целое число"
            number = value
        elif value_type == "float":
            if type(value) not in (int, float) or type(value) is bool:
                return False, "ожидалось числовое значение"
            number = float(value)
            if not math.isfinite(number):
                return False, "значение должно быть конечным числом"
        else:
            return False, f"неподдерживаемый тип: {value_type}"

        if "min" in requirements and number < requirements["min"]:
            return False, f"значение {number} меньше минимума {requirements['min']}"
        if "max" in requirements and number > requirements["max"]:
            return False, f"значение {number} больше максимума {requirements['max']}"
        return True, None
