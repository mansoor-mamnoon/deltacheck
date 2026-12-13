package deltacheck;

import tlc2.value.impl.BoolValue;
import tlc2.value.impl.FcnRcdValue;
import tlc2.value.impl.FunctionValue;
import tlc2.value.impl.IntValue;
import tlc2.value.impl.IntervalValue;
import tlc2.value.impl.ModelValue;
import tlc2.value.impl.RecordValue;
import tlc2.value.impl.SetEnumValue;
import tlc2.value.impl.StringValue;
import tlc2.value.impl.TupleValue;
import tlc2.value.impl.Value;

final class FiniteValues {
    private FiniteValues() {}

    // Remove lazy objects that can hold an evaluator, state, or environment of an old revision.
    static Value freeze(Value value) {
        return switch (value) {
            case BoolValue atomic -> atomic;
            case IntValue atomic -> atomic;
            case StringValue atomic -> atomic;
            case IntervalValue atomic -> atomic;
            case ModelValue atomic -> atomic;
            case TupleValue tuple -> {
                var children = freeze(tuple.elems);
                yield children == tuple.elems ? value : new TupleValue(children);
            }
            case RecordValue record -> {
                var children = freeze(record.values);
                yield children == record.values ? value : new RecordValue(record.names, children, record.isNormalized());
            }
            case FcnRcdValue function -> {
                var children = freeze(function.values);
                if (function.intv != null) {
                    yield children == function.values ? value : new FcnRcdValue(function.intv, children);
                }
                var domain = freeze(function.domain);
                yield children == function.values && domain == function.domain ? value
                    : new FcnRcdValue(domain, children, function.isNormalized());
            }
            case SetEnumValue set -> {
                Value[] copy = null;
                for (int i = 0; i < set.elems.size(); i++) {
                    Value child = set.elems.elementAt(i);
                    Value frozen = freeze(child);
                    if (frozen != child) {
                        if (copy == null) {
                            copy = set.elems.toArray();
                        }
                        copy[i] = frozen;
                    }
                }
                yield copy == null ? value : new SetEnumValue(copy, set.isNormalized());
            }
            case FunctionValue function -> {
                if (value.toFcnRcd() instanceof FcnRcdValue record) {
                    yield freeze(record);
                }
                throw new IllegalArgumentException("Unsupported function value " + value.getKindString());
            }
            default -> {
                if (value.toSetEnum() instanceof SetEnumValue set) {
                    set.deepNormalize();
                    yield freeze(set);
                }
                throw new IllegalArgumentException("Unsupported state value " + value.getKindString());
            }
        };
    }

    private static Value[] freeze(Value[] source) {
        Value[] result = source;
        for (int i = 0; i < source.length; i++) {
            Value frozen = freeze(source[i]);
            if (frozen != source[i]) {
                if (result == source) {
                    result = source.clone();
                }
                result[i] = frozen;
            }
        }
        return result;
    }
}
