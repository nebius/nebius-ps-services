package wirejson

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestBoundedObject(t *testing.T) {
	const doc = `{"a":[1,{"b":"\uD834\uDD1E"}]}`
	m, err := Object([]byte(doc), len(doc), 5)
	if err != nil {
		t.Fatal(err)
	}
	items := m["a"].([]any)
	if items[0] != json.Number("1") || items[1].(map[string]any)["b"] != "𝄞" {
		t.Fatal("lost original token or Unicode")
	}
	for _, example := range []struct {
		body        string
		size, nodes int
	}{
		{doc, len(doc) - 1, 5}, {doc, len(doc), 4}, {"", 10, 1},
		{`{"a":1,"\u0061":2}`, 64, 5}, {`{"a":{"b":1,"b":2}}`, 64, 7},
		{`{"a":"\uD834"}`, 64, 5}, {`{"a":"\uDD1E"}`, 64, 5}, {`{"a":"\uD834\u0001"}`, 64, 5},
		{"{\"a\":\"\xff\"}", 64, 5}, {`{}{}`, 8, 4}, {`[]`, 8, 4},
		{`{"a":` + strings.Repeat("[", 8) + "0" + strings.Repeat("]", 8) + "}", 64, 100},
	} {
		if _, err := Object([]byte(example.body), example.size, example.nodes); err == nil {
			t.Errorf("accepted invalid document %q", example.body)
		}
	}
}
