"""Host intent boundaries, not native posting observations."""
from dataclasses import replace
from uuid import uuid4
import unittest
from yadinassi.db.catalog.catalog_backend import BackendError, FieldSchema
from yadinassi.db.document.document_backend import DocumentKey
from yadinassi.db.document.document_movements import (RecorderRegisterSchema, RecorderMovementRow,
    RecorderReplacement, validate_replacement, mutation_identity)

class MovementIntentTests(unittest.TestCase):
    def setUp(self):
        self.database, self.document, self.register = uuid4(), uuid4(), uuid4()
        self.schema = RecorderRegisterSchema(self.register,(self.document,),
            (FieldSchema(uuid4(),'Flag','boolean'),))
        self.request = RecorderReplacement(self.register,
            DocumentKey(self.database,self.document,uuid4()),
            (RecorderMovementRow(1,True,(False,)),),'0'*64)
    def check(self, request): return validate_replacement(self.schema,request,self.database)
    def test_valid_partition(self): self.assertIs(self.check(self.request),self.request)
    def test_empty_replacement_still_snapshot_bound(self):
        self.check(replace(self.request,rows=()))
        with self.assertRaises(BackendError):self.check(replace(self.request,rows=(),expected_snapshot=None))
    def test_scalar_qualifier_checks_keep_empty_partition_contract(self):
        from decimal import Decimal
        field = self.schema.fields[0]
        empty = replace(self.request,rows=())
        for kind, value, malformed in (
                ('string','A',((),(True,),(65537,),[8],(8,8))),
                ('number',Decimal(1),((),(True,0,'Any'),(12,False,'Any'),
                                      (12,13,'Any'),(39,0,'Any'),(12,2,'other'),
                                      [12,2,'Any']))):
            for qualifiers in malformed:
                schema = replace(self.schema,fields=(replace(field,kind=kind,qualifiers=qualifiers),))
                request = replace(self.request,rows=(RecorderMovementRow(1,True,(value,)),))
                with self.subTest(kind=kind,qualifiers=qualifiers):
                    self.assertIs(validate_replacement(schema,empty,self.database),empty)
                    with self.assertRaises(BackendError) as caught:
                        validate_replacement(schema,request,self.database)
                    self.assertEqual(caught.exception.code,'invalid_input')

    def test_scalar_validation_does_not_change_exact_value_representation(self):
        from decimal import Decimal,Inexact,Rounded,localcontext
        field = self.schema.fields[0]
        schema = replace(self.schema,fields=(
            replace(field,kind='number',qualifiers=(12,2,'Nonnegative')),))
        with localcontext() as context:
            context.prec=2;context.traps[Inexact]=context.traps[Rounded]=True
            context.clear_flags();context.flags[Rounded]=True
            before=dict(context.flags)
            for text in ('-0E+999999999','0E-999999999','1.2300','9999999999.99'):
                value=Decimal(text)
                request=replace(self.request,rows=(RecorderMovementRow(1,True,(value,)),))
                self.assertIs(validate_replacement(schema,request,self.database),request)
                self.assertEqual(request.rows[0].values[0].as_tuple(),value.as_tuple())
            for text in ('1.23001','-0.01','10000000000','1E-999999999','NaN','sNaN'):
                request=replace(self.request,rows=(RecorderMovementRow(1,True,(Decimal(text),)),))
                with self.assertRaises(BackendError) as caught:
                    validate_replacement(schema,request,self.database)
                self.assertEqual(caught.exception.code,'invalid_input')
            self.assertEqual(dict(context.flags),before)

    def test_cross_database_refused(self):
        with self.assertRaises(BackendError):self.check(replace(self.request,recorder=replace(self.request.recorder,database_id=uuid4())))
    def test_unlisted_recorder_refused(self):
        with self.assertRaises(BackendError):self.check(replace(self.request,recorder=replace(self.request.recorder,document_id=uuid4())))
    def test_contiguous_lines_required(self):
        with self.assertRaises(BackendError):self.check(replace(self.request,rows=(RecorderMovementRow(2,True,(False,)),)))
    def test_active_is_exact_boolean(self):
        with self.assertRaises(BackendError):self.check(replace(self.request,rows=(RecorderMovementRow(1,1,(False,)),)))
    def test_scalar_types_are_not_coerced(self):
        with self.assertRaises(BackendError):self.check(replace(self.request,rows=(RecorderMovementRow(1,True,(1,)),)))
    def test_duplicate_schema_fields_refused(self):
        with self.assertRaises(BackendError):validate_replacement(replace(self.schema,fields=self.schema.fields*2),self.request,self.database)
    def test_different_recorders_have_disjoint_mutation_identity(self):
        other=replace(self.request,recorder=replace(self.request.recorder,record_id=uuid4()))
        self.assertNotEqual(mutation_identity(self.request),mutation_identity(other))
