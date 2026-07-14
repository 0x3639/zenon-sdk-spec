package nodeconformance

import (
	"encoding/hex"
	"encoding/json"
	"math/big"
	"os"
	"reflect"
	"sort"
	"strings"
	"testing"

	"github.com/zenon-network/go-zenon/chain/nom"
	"github.com/zenon-network/go-zenon/common/types"
	"github.com/zenon-network/go-zenon/pow"
	rpcembedded "github.com/zenon-network/go-zenon/rpc/api/embedded"
	nodeabi "github.com/zenon-network/go-zenon/vm/abi"
	"github.com/zenon-network/go-zenon/vm/constants"
	"github.com/zenon-network/go-zenon/vm/embedded/definition"
	"github.com/zenon-network/go-zenon/vm/embedded/implementation"
)

type abiDocument struct {
	Contracts []struct {
		Name    string `json:"name"`
		Entries []struct {
			Type   string `json:"type"`
			Name   string `json:"name"`
			Inputs []struct {
				Type string `json:"type"`
			} `json:"inputs"`
		} `json:"entries"`
	} `json:"contracts"`
}

type rootDocument struct {
	Constants struct {
		RPCMaxPageSize   uint32 `json:"rpcMaxPageSize"`
		CoinDecimals     int64  `json:"coinDecimals"`
		OneCoinBaseUnits string `json:"oneCoinBaseUnits"`
		Embedded         struct {
			ProjectCreationAmount   string `json:"projectCreationAmount"`
			ProjectZnnMaximumFunds  string `json:"projectZnnMaximumFunds"`
			ProjectQsrMaximumFunds  string `json:"projectQsrMaximumFunds"`
			PillarRegisterZnnAmount string `json:"pillarRegisterZnnAmount"`
			PillarRegisterQsrAmount string `json:"pillarRegisterQsrAmount"`
			SentinelRegisterZnn     string `json:"sentinelRegisterZnnAmount"`
			SentinelRegisterQsr     string `json:"sentinelRegisterQsrAmount"`
			StakeMinimumAmount      string `json:"stakeMinimumAmount"`
			FuseMinimumQsrAmount    string `json:"fuseMinimumQsrAmount"`
			TokenIssueFeeAmount     string `json:"tokenIssueFeeAmount"`
		} `json:"embedded"`
	} `json:"constants"`
}

func loadJSON(t *testing.T, relative string, target any) {
	t.Helper()
	data, err := os.ReadFile(relative)
	if err != nil {
		t.Fatal(err)
	}
	if err := json.Unmarshal(data, target); err != nil {
		t.Fatal(err)
	}
}

func canonicalABIs() map[string]nodeabi.ABIContract {
	return map[string]nodeabi.ABIContract{
		"Accelerator": definition.ABIAccelerator,
		"Bridge":      definition.ABIBridge,
		"Common":      definition.ABICommon,
		"Htlc":        definition.ABIHtlc,
		"Liquidity":   definition.ABILiquidity,
		"Pillar":      definition.ABIPillars,
		"Plasma":      definition.ABIPlasma,
		"Sentinel":    definition.ABISentinel,
		"Spork":       definition.ABISpork,
		"Stake":       definition.ABIStake,
		"Swap":        definition.ABISwap,
		"Token":       definition.ABIToken,
	}
}

func TestEmbeddedABICatalogExactlyMatchesCanonicalNode(t *testing.T) {
	var spec abiDocument
	loadJSON(t, "../../../spec/embedded-abi.json", &spec)
	wantContracts := canonicalABIs()
	if len(spec.Contracts) != len(wantContracts) {
		t.Fatalf("contract count: spec=%d node=%d", len(spec.Contracts), len(wantContracts))
	}
	for _, contract := range spec.Contracts {
		nodeContract, ok := wantContracts[contract.Name]
		if !ok {
			t.Errorf("spec has unknown contract %s", contract.Name)
			continue
		}
		wantSignatures := map[string]bool{}
		for _, entry := range contract.Entries {
			if entry.Type != "function" {
				continue
			}
			parts := make([]string, len(entry.Inputs))
			for i, input := range entry.Inputs {
				parts[i] = input.Type
			}
			wantSignatures[entry.Name+"("+strings.Join(parts, ",")+")"] = true
		}
		gotSignatures := map[string]bool{}
		for _, method := range nodeContract.Methods {
			gotSignatures[method.Sig()] = true
		}
		if !reflect.DeepEqual(wantSignatures, gotSignatures) {
			want := sortedSet(wantSignatures)
			got := sortedSet(gotSignatures)
			t.Errorf("%s signatures differ\nspec: %v\nnode: %v", contract.Name, want, got)
		}
	}
}

func sortedSet(items map[string]bool) []string {
	result := make([]string, 0, len(items))
	for item := range items {
		result = append(result, item)
	}
	sort.Strings(result)
	return result
}

func TestCanonicalNodeRejectsNonProtocolABIShapes(t *testing.T) {
	for _, typeName := range []string{"tuple", "tuple(uint256,string)", "uint8[2][2]"} {
		if _, err := nodeabi.NewType(typeName); err == nil {
			t.Errorf("canonical node unexpectedly accepted %q", typeName)
		}
	}
	for _, typeName := range []string{"address", "bool", "string", "bytes", "bytes1", "bytes32", "int8", "int256", "uint8", "uint256", "address[]", "uint32[2]", "hash", "tokenStandard"} {
		if _, err := nodeabi.NewType(typeName); err != nil {
			t.Errorf("canonical node rejected %q: %v", typeName, err)
		}
	}
	for size := 1; size <= 32; size++ {
		if _, err := nodeabi.NewType("bytes" + big.NewInt(int64(size)).String()); err != nil {
			t.Errorf("canonical node rejected bytes%d: %v", size, err)
		}
	}
	for width := 8; width <= 256; width += 8 {
		for _, prefix := range []string{"int", "uint"} {
			typeName := prefix + big.NewInt(int64(width)).String()
			if _, err := nodeabi.NewType(typeName); err != nil {
				t.Errorf("canonical node rejected %s: %v", typeName, err)
			}
		}
	}
}

func TestCanonicalConstantsMatchSpec(t *testing.T) {
	var spec rootDocument
	loadJSON(t, "../../../spec/znn-sdk.json", &spec)
	if spec.Constants.RPCMaxPageSize != 1024 || spec.Constants.CoinDecimals != 8 || spec.Constants.OneCoinBaseUnits != big.NewInt(constants.Decimals).String() {
		t.Fatalf("base constants do not match: %+v", spec.Constants)
	}
	wants := map[string]string{
		"projectCreationAmount":     spec.Constants.Embedded.ProjectCreationAmount,
		"projectZnnMaximumFunds":    spec.Constants.Embedded.ProjectZnnMaximumFunds,
		"projectQsrMaximumFunds":    spec.Constants.Embedded.ProjectQsrMaximumFunds,
		"pillarRegisterZnnAmount":   spec.Constants.Embedded.PillarRegisterZnnAmount,
		"pillarRegisterQsrAmount":   spec.Constants.Embedded.PillarRegisterQsrAmount,
		"sentinelRegisterZnnAmount": spec.Constants.Embedded.SentinelRegisterZnn,
		"sentinelRegisterQsrAmount": spec.Constants.Embedded.SentinelRegisterQsr,
		"stakeMinimumAmount":        spec.Constants.Embedded.StakeMinimumAmount,
		"fuseMinimumQsrAmount":      spec.Constants.Embedded.FuseMinimumQsrAmount,
		"tokenIssueFeeAmount":       spec.Constants.Embedded.TokenIssueFeeAmount,
	}
	gots := map[string]string{
		"projectCreationAmount":     constants.ProjectCreationAmount.String(),
		"projectZnnMaximumFunds":    constants.ProjectZnnMaximumFunds.String(),
		"projectQsrMaximumFunds":    constants.ProjectQsrMaximumFunds.String(),
		"pillarRegisterZnnAmount":   constants.PillarStakeAmount.String(),
		"pillarRegisterQsrAmount":   constants.PillarQsrStakeBaseAmount.String(),
		"sentinelRegisterZnnAmount": constants.SentinelZnnRegisterAmount.String(),
		"sentinelRegisterQsrAmount": constants.SentinelQsrDepositAmount.String(),
		"stakeMinimumAmount":        constants.StakeMinAmount.String(),
		"fuseMinimumQsrAmount":      constants.FuseMinAmount.String(),
		"tokenIssueFeeAmount":       constants.TokenIssueAmount.String(),
	}
	if !reflect.DeepEqual(wants, gots) {
		t.Errorf("embedded constants differ\nspec: %v\nnode: %v", wants, gots)
	}
}

func TestCanonicalPrimitiveAndHashRules(t *testing.T) {
	for _, value := range []string{types.ZeroAddress.String(), types.PillarContract.String(), types.BridgeContract.String()} {
		parsed, err := types.ParseAddress(value)
		if err != nil || parsed.String() != value || len(parsed.Bytes()) != 20 {
			t.Fatalf("address round trip failed for %s: %v", value, err)
		}
	}
	for _, value := range []string{types.ZeroTokenStandard.String(), types.ZnnTokenStandard.String(), types.QsrTokenStandard.String()} {
		parsed, err := types.ParseZTS(value)
		if err != nil || parsed.String() != value || len(parsed.Bytes()) != 10 {
			t.Fatalf("ZTS round trip failed for %s: %v", value, err)
		}
	}
	hash := types.NewHash([]byte("abc"))
	hh := types.HashHeight{Hash: hash, Height: 0x0102030405060708}
	bytes := hh.Bytes()
	if len(bytes) != 40 || hex.EncodeToString(bytes[32:]) != "0102030405060708" {
		t.Fatalf("HashHeight bytes are not hash || u64be: %x", bytes)
	}
}

func TestCanonicalAccountBlockHashAndPoW(t *testing.T) {
	block := &nom.AccountBlock{
		BlockType: nom.BlockTypeUserSend, Address: types.ZeroAddress,
		ToAddress: types.PlasmaContract, Amount: big.NewInt(0),
		TokenStandard: types.ZeroTokenStandard,
	}
	first := block.ComputeHash()
	second := block.ComputeHash()
	if first != second || len(first.Bytes()) != 32 {
		t.Fatal("account block hash is not deterministic SHA3-256 output")
	}
	block.Difficulty = 1
	dataHash := pow.GetAccountBlockHash(block)
	nonce := pow.GetPoWNonce(big.NewInt(1), dataHash)
	if len(nonce) != 8 {
		t.Fatalf("PoW nonce length=%d", len(nonce))
	}
	copy(block.Nonce.Data[:], nonce)
	if !pow.CheckPoWNonce(block) {
		t.Fatal("node rejected nonce generated under its own threshold rule")
	}
}

func TestCanonicalEmbeddedTokenValidation(t *testing.T) {
	depositData := definition.ABICommon.PackMethodPanic(definition.DepositQsrMethodName)
	deposit := &implementation.DepositQsrMethod{MethodName: definition.DepositQsrMethodName}
	valid := &nom.AccountBlock{Amount: big.NewInt(1), TokenStandard: types.QsrTokenStandard, Data: depositData}
	if err := deposit.ValidateSendBlock(valid); err != nil {
		t.Fatalf("QSR deposit rejected: %v", err)
	}
	invalid := &nom.AccountBlock{Amount: big.NewInt(1), TokenStandard: types.ZnnTokenStandard, Data: depositData}
	if err := deposit.ValidateSendBlock(invalid); err == nil {
		t.Fatal("ZNN DepositQsr unexpectedly accepted")
	}

	cancelData := definition.ABIPlasma.PackMethodPanic(definition.CancelFuseMethodName, types.ZeroHash)
	cancel := &implementation.CancelFuseMethod{MethodName: definition.CancelFuseMethodName}
	for _, token := range []types.ZenonTokenStandard{types.ZnnTokenStandard, types.QsrTokenStandard, types.ZeroTokenStandard} {
		block := &nom.AccountBlock{Amount: big.NewInt(0), TokenStandard: token, Data: cancelData}
		if err := cancel.ValidateSendBlock(block); err != nil {
			t.Errorf("zero-amount CancelFuse token %s rejected: %v", token, err)
		}
	}
}

func TestCanonicalCorrectedModelJSONKeys(t *testing.T) {
	timeJSON, err := json.Marshal(definition.TimeChallengeInfo{})
	if err != nil {
		t.Fatal(err)
	}
	assertKeys(t, timeJSON, []string{"ChallengeStartHeight", "MethodName", "ParamsHash"})
	fusionJSON, err := json.Marshal(rpcembedded.FusionEntry{QsrAmount: big.NewInt(0)})
	if err != nil {
		t.Fatal(err)
	}
	assertKeys(t, fusionJSON, []string{"beneficiary", "expirationHeight", "id", "qsrAmount"})
}

func assertKeys(t *testing.T, data []byte, expected []string) {
	t.Helper()
	var object map[string]any
	if err := json.Unmarshal(data, &object); err != nil {
		t.Fatal(err)
	}
	actual := make([]string, 0, len(object))
	for key := range object {
		actual = append(actual, key)
	}
	sort.Strings(actual)
	if !reflect.DeepEqual(actual, expected) {
		t.Fatalf("JSON keys differ: got %v want %v", actual, expected)
	}
}
